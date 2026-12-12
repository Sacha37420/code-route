"""Outillage commun : vrais jetons RS256 signés par une clé locale, simulacres
de tout ce qui sort du conteneur.

Seul le TÉLÉCHARGEMENT du JWKS de Keycloak est remplacé. Tout le reste de
`KeycloakJWTAuthentication` (signature, expiration, azp, groupes, email)
s'exécute réellement — c'est le Verrou 2 de CLAUDE.md.

IA du lab (chantier « modal-ia ») : `FauxReseau` remplace `requests.post` du client
commun `api.lab_ai` — faux Keycloak (compte de service), faux oauth-hub (clé),
faux Modal. Le client lui-même s'exécute réellement.
"""
import json
import time
from unittest import mock

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from api.authentication import KeycloakJWTAuthentication
from api.models import FicheCours, Question, Reponse, SiteExterne, Theme

CLIENT_ID = 'code-route'
GROUPES = 'developers,famille'
ADMIN = 'admin@ssolab.local'

CLE_RSA = rsa.generate_private_key(public_exponent=65537, key_size=2048)
AUTRE_CLE_RSA = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class JwksLocal:
    class _Cle:
        key = CLE_RSA.public_key()

    def get_signing_key_from_jwt(self, token):
        return self._Cle()


_ABSENT = object()


def jeton(uid='alice', groups=('famille',), azp=CLIENT_ID, email=_ABSENT, duree=300, cle=CLE_RSA):
    claims = {'sub': f'sub-{uid}', 'preferred_username': uid, 'azp': azp,
              'exp': int(time.time()) + duree}
    if groups is not None:
        claims['groups'] = list(groups)
    if email is _ABSENT:
        email = f'{uid}@ssolab.local'
    if email is not None:
        claims['email'] = email
    return jwt.encode(claims, cle, algorithm='RS256')


def client(uid='alice', **kw):
    """Client portant un vrai jeton : passe par la classe d'authentification réelle."""
    c = APIClient()
    c.jeton = jeton(uid, **kw)
    c.credentials(HTTP_AUTHORIZATION=f'Bearer {c.jeton}')
    return c


# ── IA du lab : faux Keycloak, faux oauth-hub, faux Modal ──────────────────────

HUB = 'http://faux-hub:8000'
KC_TOKEN = 'http://faux-keycloak:8080/realms/ssolab/protocol/openid-connect/token'
MODAL = 'https://faux--code-route-chat.modal.run'
URL_CLE = f'{HUB}/api/ai/{CLIENT_ID}/key'
MANAGE_URL = f'/oauth-hub/ai?app={CLIENT_ID}'
# Budget épuisé : lien vers « Mes clés » (consommation Modal), contrat modal-ia I3 v7.
MANAGE_URL_BUDGET = '/oauth-hub/keys'
CLE_MODAL = 'ws-SECRET-modal-0123'
SECRET_SERVICE = 'secret-du-compte-de-service'
# Tout ce qui ne doit jamais sortir dans une réponse de l'API ni en base.
SECRETS = (CLE_MODAL, 'wk-ID-modal', SECRET_SERVICE, 'jeton-du-service', HUB, MODAL, 'modal.run')

REGLAGES_IA = dict(
    LAB_AI_APP=CLIENT_ID,
    LAB_AI_OAUTH_HUB_URL=HUB,
    LAB_AI_SERVICE_CLIENT_ID='code-route-admin',
    LAB_AI_SERVICE_CLIENT_SECRET=SECRET_SERVICE,
    LAB_AI_KEYCLOAK_TOKEN_URL=KC_TOKEN,
    # 0 : un 503 de Modal devient aussitôt `warming`, sans attente.
    LAB_AI_WAIT_S=0,
    LAB_AI_TIMEOUT_S=5,
)


class Rep:
    """Réponse `requests` minimale."""

    def __init__(self, status, corps=None, brut=None):
        self.status_code = status
        self._corps = corps
        self._brut = brut

    def json(self):
        if self._brut is not None:
            return json.loads(self._brut)
        if self._corps is None:
            raise ValueError('pas de JSON')
        return self._corps


def cle_ok():
    return Rep(200, {'app': CLIENT_ID, 'auth_scheme': 'modal-proxy', 'key_id': 'wk-ID-modal',
                     'key_secret': CLE_MODAL, 'endpoints': {'chat': MODAL}})


def hub_409(code='not_ready', state=None):
    return Rep(409, {'code': code, 'detail': 'phrase du hub', 'state': state,
                     'manage_url': '/oauth-hub/ai'})


def modal_json(objet, finish='stop'):
    """Réponse `chat/completions` dont le contenu est `objet` (sérialisé s'il n'est pas une chaîne)."""
    contenu = objet if isinstance(objet, str) else json.dumps(objet)
    return Rep(200, {'choices': [{'index': 0, 'finish_reason': finish,
                                  'message': {'role': 'assistant', 'content': contenu}}],
                     'usage': {'prompt_tokens': 1, 'completion_tokens': 1}})


class FauxReseau:
    """Remplace `api.lab_ai.requests.post`. Une file de réponses par cible ;
    la dernière réponse d'une file est rejouée indéfiniment."""

    def __init__(self, hub=None, modal=None):
        self.files = {'hub': list(hub or [cle_ok()]), 'modal': list(modal or []),
                      'keycloak': [Rep(200, {'access_token': 'jeton-du-service', 'expires_in': 300})]}
        self.appels = []

    def __call__(self, url, **kw):
        cible = ('keycloak' if url == KC_TOKEN else 'hub' if url.startswith(HUB)
                 else 'modal' if url.startswith(MODAL) else None)
        self.appels.append((cible, url, kw))
        if cible is None:
            raise AssertionError(f'URL inattendue : {url}')
        file = self.files[cible]
        if not file:
            raise AssertionError(f'aucune réponse prévue pour {cible}')
        item = file.pop(0) if len(file) > 1 else file[0]
        if isinstance(item, BaseException):
            raise item
        return item

    def vers(self, cible):
        return [a for a in self.appels if a[0] == cible]

    def messages_envoyes(self):
        """Corps `chat/completions` envoyés à Modal."""
        return [kw['json'] for _, _, kw in self.vers('modal')]


@override_settings(
    KEYCLOAK_CLIENT_ID=CLIENT_ID,
    KEYCLOAK_REQUIRED_GROUPS=GROUPES,
    ADMIN_EMAILS={ADMIN},
    STORAGE_INTERNAL_URL='http://storage.test',
    STORAGE_NAMESPACE='code-route',
    **REGLAGES_IA,
)
class CasRoute(TestCase):
    """Base : JWKS local, banque vidée de ses données d'amorçage, aucun réseau."""

    @classmethod
    def setUpTestData(cls):
        # Les migrations amorcent thèmes, fiches, questions et sites : on part de zéro.
        Question.objects.all().delete()
        FicheCours.objects.all().delete()
        SiteExterne.objects.all().delete()
        Theme.objects.all().delete()

    def _patch(self, *a, **kw):
        p = mock.patch(*a, **kw)
        m = p.start()
        self.addCleanup(p.stop)
        return m

    def setUp(self):
        super().setUp()
        from api import lab_ai
        lab_ai._forget_service_token()
        self.addCleanup(lab_ai._forget_service_token)
        # Réseau de l'IA fermé par défaut : tout appel non prévu par un test échoue.
        self.reseau = FauxReseau(hub=[AssertionError('appel à oauth-hub non prévu')])

        p = mock.patch.object(KeycloakJWTAuthentication, '_get_jwks_client',
                              classmethod(lambda cls: JwksLocal()))
        p.start()
        self.addCleanup(p.stop)

        # Celery : l'envoi au courtier (Redis) est remplacé ; les tâches sont
        # testées en appel direct.
        self.tache_analyse = self._patch('api.views.analyser_resultats')
        self.tache_generation = self._patch('api.views.generer_questions')
        # storage : tout appel HTTP non prévu par un test est une erreur.
        hors_reseau = AssertionError('appel HTTP vers storage non simulé')
        # `api.storage_client` et `api.lab_ai` partagent le même module `requests` :
        # un seul `requests.post` remplacé, aiguillé selon l'adresse appelée.
        self.http_post = mock.Mock(side_effect=hors_reseau)
        self._patch('requests.post', side_effect=self._aiguiller_post)
        self.http_get = self._patch('api.storage_client.requests.get', side_effect=hors_reseau)
        self.http_delete = self._patch('api.storage_client.requests.delete', side_effect=hors_reseau)
        self.admin = client('admin')
        self.alice = client('alice')
        self.bob = client('bob')

    def _aiguiller_post(self, url, *a, **kw):
        if url.startswith('http://storage.test'):
            return self.http_post(url, *a, **kw)
        return self.reseau(url, **kw)

    def reseau_ia(self, **files):
        """Installe un faux réseau d'IA (oauth-hub, Keycloak, Modal) et le rend."""
        self.reseau = FauxReseau(**files)
        return self.reseau


def creer_theme(nom='Signalisation', ordre=0):
    return Theme.objects.create(nom=nom, ordre=ordre)


def creer_question(theme, enonce='Que signifie ce panneau ?', bonnes=('Stop',), fausses=('Cédez', 'Rien'),
                   **champs):
    """Question validée par défaut ; renvoie (question, ids des bonnes, ids des fausses)."""
    champs.setdefault('type', 'qcm_unique' if len(bonnes) == 1 else 'qcm_multiple')
    champs.setdefault('difficulte', 'facile')
    q = Question.objects.create(theme=theme, enonce=enonce, **champs)
    ok = [Reponse.objects.create(question=q, texte=t, correcte=True).id for t in bonnes]
    ko = [Reponse.objects.create(question=q, texte=t, correcte=False, explication=f'piège : {t}').id
          for t in fausses]
    return q, ok, ko
