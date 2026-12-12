"""IA du lab (Modal, par oauth-hub) — chantier « modal-ia », I3/I4.

Vue qui consulte l'IA — lancement d'une génération (`generation-ia/lancer/`,
`lab_ai.status` avec le jeton de l'administrateur, sans appeler le modèle) :
- oauth-hub répond `not_ready` ⇒ 409 `ai_not_ready` avec `manage_url`, rien créé ;
- `budget_reached` ⇒ 409 `ai_budget` ; 403 ⇒ `ai_not_allowed` sans lien ;
- aucune réponse imprévue d'oauth-hub ne donne une 500 ni ne laisse passer un secret.
`ai_warming` (503 de Modal) ne peut venir que du modèle : la vue ne l'appelle pas ;
il est enregistré par les tâches (`test_metier`, `test_echec_de_l_ia_enregistre_son_code`).
L'assistant fiches est retiré (D5) : 410 `ai_feature_removed`, sans appel.
Enfin, la purge de la clé Mistral (migrations 0011 et 0012).
"""
import requests
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from api import lab_ai
from api.models import GenerationIA

from .outils import MANAGE_URL, MANAGE_URL_BUDGET, SECRETS, URL_CLE, CasRoute, Rep, cle_ok, creer_question, creer_theme, hub_409, jeton

LANCER = '/api/generation-ia/lancer/'


class LancementGenerationTests(CasRoute):

    def setUp(self):
        super().setUp()
        self.theme = creer_theme()
        creer_question(self.theme)
        self.corps = {'theme_id': self.theme.id, 'difficulte': 'facile', 'nombre_demande': 2}

    def _lancer(self):
        return self.admin.post(LANCER, self.corps, format='json')

    def assertSansSecret(self, r):
        texte = r.content.decode()
        for secret in SECRETS:
            self.assertNotIn(secret, texte)

    def assertRienLance(self):
        self.assertEqual(GenerationIA.objects.count(), 0)
        self.tache_generation.delay.assert_not_called()

    def test_ia_pas_activee_409_avec_lien(self):
        reseau = self.reseau_ia(hub=[hub_409('not_ready')])
        r = self._lancer()
        self.assertEqual(r.status_code, 409, r.content)
        self.assertEqual(r.json(), {'code': 'ai_not_ready', 'detail': lab_ai._ERRORS['not_ready'][1],
                                    'manage_url': MANAGE_URL,
                                    'manage_label': "Activer l'IA de cette application"})
        self.assertEqual(reseau.vers('modal'), [])
        self.assertRienLance()

    def test_ia_en_construction_409_avec_etat_et_texte_du_lien(self):
        """I3 v7 : le `state` du 409 d'oauth-hub choisit la phrase et le texte du lien."""
        for state, label in (('building', 'Suivre la construction'), ('error', "Voir l'erreur et relancer"),
                             ('stopping', 'Voir « Mes IA »'), ('outdated', "Mettre à jour l'IA")):
            with self.subTest(state=state):
                self.reseau_ia(hub=[hub_409('not_ready', state=state)])
                r = self._lancer()
                self.assertEqual(r.status_code, 409, r.content)
                corps = r.json()
                self.assertEqual((corps['code'], corps['state'], corps['manage_label'], corps['manage_url']),
                                 ('ai_not_ready', state, label, MANAGE_URL))
                self.assertEqual(corps, lab_ai.LabAIError('not_ready', state).as_dict())
        self.assertRienLance()

    def test_budget_atteint_409_avec_lien(self):
        self.reseau_ia(hub=[hub_409('budget_reached')])
        r = self._lancer()
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json(), {'code': 'ai_budget', 'detail': lab_ai._ERRORS['budget'][1],
                                    'manage_url': MANAGE_URL_BUDGET,
                                    'manage_label': 'Voir ma consommation Modal'})
        self.assertNotIn('state', r.json())
        self.assertRienLance()

    def test_app_non_autorisee_403_sans_lien(self):
        self.reseau_ia(hub=[Rep(403, {'code': 'forbidden'})])
        r = self._lancer()
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()['code'], 'ai_not_allowed')
        self.assertNotIn('manage_url', r.json())
        self.assertRienLance()

    def test_aucune_500_ni_fuite_sur_reponse_imprevue(self):
        pannes = {
            'hub illisible': Rep(200, brut='<html>'),
            'hub clé incomplète': Rep(200, {'key_id': 'wk-ID-modal'}),
            'hub 500': Rep(500),
            'hub 409 inconnu': Rep(409, {'code': 'autre'}),
            'hub injoignable': requests.ConnectionError(f'{URL_CLE} refusé'),
            'hub délai': requests.Timeout(f'{URL_CLE} lent'),
            'hub redirige': Rep(302),
        }
        for panne, rep in pannes.items():
            with self.subTest(panne=panne):
                self.reseau_ia(hub=[rep])
                r = self._lancer()
                self.assertIn(r.status_code, (502, 504))
                self.assertTrue(r.json()['code'].startswith('ai_'))
                self.assertSansSecret(r)
        self.assertRienLance()

    def test_lancement_paye_avec_le_jeton_de_l_administrateur(self):
        jeton_admin = jeton('admin')
        self.admin.credentials(HTTP_AUTHORIZATION=f'Bearer {jeton_admin}')
        reseau = self.reseau_ia(hub=[cle_ok()])
        r = self._lancer()
        self.assertEqual(r.status_code, 201, r.content)
        (_, url, kw), = reseau.vers('hub')
        self.assertEqual(url, URL_CLE)
        self.assertEqual(kw['headers'], {'Authorization': f'Bearer {jeton_admin}'})
        self.assertNotIn('json', kw)
        self.assertEqual(reseau.vers('keycloak'), [])   # pas de compte de service
        self.assertEqual(reseau.vers('modal'), [])      # vérification seulement
        g = GenerationIA.objects.get()
        self.assertEqual((g.owner_sub, g.statut), ('sub-admin', 'en_cours'))
        self.tache_generation.delay.assert_called_once_with(g.id)
        self.assertSansSecret(r)


class EtatDeLIATests(CasRoute):
    """`GET /api/ai-status/` (I3 v7) : état de l'IA pour l'utilisateur connecté, payé par son
    jeton, sans appeler le modèle ; refusé sans jeton ; jamais en cache."""

    URL = '/api/ai-status/'

    def test_prete(self):
        reseau = self.reseau_ia(hub=[cle_ok()])
        r = self.alice.get(self.URL)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json(), {'ready': True, 'code': None, 'state': None})
        self.assertEqual(r['Cache-Control'], 'no-store')
        self.assertEqual(reseau.vers('modal'), [])
        self.assertEqual(reseau.vers('keycloak'), [])
        for secret in SECRETS:
            self.assertNotIn(secret, r.content.decode())

    def test_en_construction(self):
        self.reseau_ia(hub=[hub_409('not_ready', state='building')])
        r = self.alice.get(self.URL)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {'ready': False, 'code': 'not_ready', 'state': 'building',
                                    'detail': lab_ai.LabAIError('not_ready', 'building').detail,
                                    'manage_url': MANAGE_URL, 'manage_label': 'Suivre la construction'})

    def test_budget(self):
        self.reseau_ia(hub=[hub_409('budget_reached')])
        r = self.alice.get(self.URL)
        self.assertEqual((r.status_code, r.json()['code'], r.json()['manage_url'], r.json()['manage_label']),
                         (200, 'budget', MANAGE_URL_BUDGET, 'Voir ma consommation Modal'))

    def test_hub_injoignable_502_ai(self):
        self.reseau_ia(hub=[requests.ConnectionError(f'{URL_CLE} refusé')])
        r = self.alice.get(self.URL)
        self.assertEqual((r.status_code, r.json()['code']), (502, 'ai_unavailable'))
        self.assertEqual(r['Cache-Control'], 'no-store')
        self.assertNotIn(URL_CLE, r.content.decode())

    def test_sans_jeton_refuse_sans_appel(self):
        from rest_framework.test import APIClient
        r = APIClient().get(self.URL)
        self.assertIn(r.status_code, (401, 403))
        self.assertEqual(self.reseau.appels, [])


class AssistantFichesRetireTests(CasRoute):
    """D5 : l'assistant fiches (Mistral Agents + recherche web) a disparu sans équivalent.
    La route garde son chemin et répond 410 avec un code stable."""

    URL = '/api/assistant-fiches/message/'

    def test_410_pour_l_administrateur_sans_appel(self):
        theme = creer_theme()
        for corps in ({'message': 'bonjour', 'theme_id': theme.id},
                      {'message': 'suite', 'conversation_id': 'conv-1'}, {}):
            with self.subTest(corps=corps):
                r = self.admin.post(self.URL, corps, format='json')
                self.assertEqual(r.status_code, 410)
                self.assertEqual(r.json(), {'code': 'ai_feature_removed',
                                            'detail': "L'assistant fiches a été retiré de l'application."})
        self.assertEqual(self.reseau.appels, [])

    def test_toujours_ferme_aux_usagers(self):
        self.assertEqual(self.alice.post(self.URL, {'message': 'x'}, format='json').status_code, 403)


class MigrationPurgeTests(TransactionTestCase):
    """0011 vide la clé Mistral, 0012 retire la table : aucune clé ne reste en base."""

    AVANT = [('api', '0010_corriger_question_panneau_danger')]

    def _migrer(self, cible):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(cible)

    def _dernieres(self):
        return MigrationExecutor(connection).loader.graph.leaf_nodes()

    def test_purge_puis_retrait(self):
        self.addCleanup(lambda: self._migrer(self._dernieres()))
        self._migrer(self.AVANT)
        with connection.cursor() as cur:
            cur.execute(
                "INSERT INTO configuration_mistral (id, actif, api_key, modele, updated_at)"
                " VALUES (1, true, %s, %s, now())",
                ['gAAAAA-cle-chiffree-du-lab', 'mistral-large-latest'])

        self._migrer([('api', '0011_purger_cle_mistral')])
        with connection.cursor() as cur:
            cur.execute('SELECT count(*) FROM configuration_mistral')
            self.assertEqual(cur.fetchone()[0], 0)

        self._migrer(self._dernieres())
        tables = connection.introspection.table_names()
        self.assertNotIn('configuration_mistral', tables)
        with connection.cursor() as cur:
            gen = [c.name for c in connection.introspection.get_table_description(cur, 'generations_ia')]
            quiz = [c.name for c in connection.introspection.get_table_description(cur, 'quiz_sessions')]
        self.assertIn('owner_sub', gen)
        self.assertIn('erreur_code', gen)
        self.assertIn('utilisateur_sub', quiz)
        # Aucune table de l'app ne garde une colonne de clé.
        with connection.cursor() as cur:
            for table in tables:
                noms = [c.name for c in connection.introspection.get_table_description(cur, table)]
                self.assertFalse([n for n in noms if 'api_key' in n], table)
