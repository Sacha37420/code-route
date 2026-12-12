"""Réponse JSON de l'IA du lab, au nom d'un utilisateur — chantier « modal-ia » (I3, I4).

Le nom du module est historique (l'app appelait Mistral) ; il passe désormais par
le client commun `lab_ai.chat` (Modal, par oauth-hub) : plus aucune clé de
fournisseur n'est saisie, stockée ni déchiffrée dans code-route.

Une seule fonction publique : `completer_json()`. L'assistant fiches et la
recherche web « Deepsearch » (API Agents de Mistral, connecteur `web_search`)
ont disparu sans équivalent (D5).

Qui paie (D1) — exactement l'un des deux :
- `user_token`   : jeton Keycloak brut de la requête (vue appelée par la personne) ;
- `on_behalf_of` : `sub` de la personne (tâche Celery, sans jeton) — l'élève dont
  on analyse les résultats, l'administrateur qui a lancé une génération.

Le modèle reçoit le schéma dans le prompt **et** en `response_format`
(`json_schema`, format OpenAI standard). La réponse est relue ici : du JSON qui
n'est pas un objet, un champ obligatoire absent ou de mauvais type, ou une réponse
tronquée lèvent `LabAIError('bad_response')` (502) — jamais une 500. Le détail
(questions, réponses) est validé par l'appelant (`tasks.generer_questions`).

Toute erreur est une `lab_ai.LabAIError`.
"""
import json

from . import lab_ai

MAX_TOKENS = 4096

_JSON_TYPES = {
    'object': lambda v: isinstance(v, dict),
    'array': lambda v: isinstance(v, list),
    'string': lambda v: isinstance(v, str),
    'boolean': lambda v: isinstance(v, bool),
    'integer': lambda v: isinstance(v, int) and not isinstance(v, bool),
    'number': lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
}


def _conforme(data, schema) -> bool:
    """Contrôle de forme au premier niveau : objet, champs obligatoires présents,
    type et `enum` des champs décrits."""
    if not isinstance(data, dict):
        return False
    properties = schema.get('properties') or {}
    for name in schema.get('required') or []:
        if name not in data:
            return False
    for name, value in data.items():
        spec = properties.get(name)
        if spec is None:
            continue   # champ en trop : ignoré, l'appelant ne lit que ce qu'il connaît
        types = spec.get('type')
        types = types if isinstance(types, list) else [types]
        if 'null' in types and value is None:
            continue
        checks = [_JSON_TYPES[t] for t in types if t in _JSON_TYPES]
        if checks and not any(check(value) for check in checks):
            return False
        if 'enum' in spec and value not in spec['enum']:
            return False
    return True


def completer_json(system: str, message: str, schema: dict, *, user_token=None,
                   on_behalf_of=None) -> dict:
    """Appelle le modèle `chat` de l'app et renvoie l'objet JSON rendu, déjà contrôlé."""
    messages = [
        {'role': 'system',
         'content': f'{system}\n\nRéponds uniquement par un objet JSON respectant ce schéma :\n'
                    f'{json.dumps(schema, ensure_ascii=False)}'},
        {'role': 'user', 'content': message},
    ]
    reponse = lab_ai.chat(
        messages,
        response_format={
            'type': 'json_schema',
            'json_schema': {'name': 'reponse', 'schema': schema},
        },
        max_tokens=MAX_TOKENS,
        temperature=0,
        user_token=user_token,
        on_behalf_of=on_behalf_of,
    )
    # Tronquée : le JSON est incomplet, inutile d'essayer de le lire.
    if reponse['finish_reason'] == 'length':
        raise lab_ai.LabAIError('bad_response')
    try:
        data = json.loads(reponse['content'] or '')
    except (TypeError, ValueError):
        raise lab_ai.LabAIError('bad_response') from None
    if not _conforme(data, schema):
        raise lab_ai.LabAIError('bad_response')
    return data
