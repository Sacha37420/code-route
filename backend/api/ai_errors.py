"""Réponse uniforme d'une vue quand l'IA du lab échoue — chantier « modal-ia » (I3 v7).

Mince enveloppe de `LabAIError.as_dict()` (`api/lab_ai.py`, copie du gabarit) :
`{"code": "ai_<code>", "detail", "manage_url"?, "manage_label"?, "state"?}` avec le statut
HTTP de l'erreur. Phrase, lien et texte du lien viennent tous de `lab_ai` — rien n'est
recalculé ici.
"""
from rest_framework.response import Response

from .lab_ai import LabAIError


def ai_error_response(exc: LabAIError) -> Response:
    return Response(exc.as_dict(), status=exc.status)
