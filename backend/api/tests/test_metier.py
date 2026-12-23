"""Règles métier : moteur de quiz et notation, banque de questions, illustrations
(storage simulé), tâches d'analyse et de génération (IA du lab simulée au niveau
de `requests.post`, cf. `outils.FauxReseau`)."""
import importlib
import json
from unittest import mock

import requests
from django.apps import apps as django_apps
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from api import storage_client, tasks, views
from api.models import (
    AnalyseIA, FicheCours, GenerationIA, Question, QuizReponse, QuizSession, Reponse,
)
from .outils import CasRoute, Rep, creer_question, creer_theme, hub_409, modal_json


class DemarrerQuizTests(CasRoute):

    def setUp(self):
        super().setUp()
        self.t1, self.t2 = creer_theme('Signalisation'), creer_theme('Priorités', 1)
        self.faciles = [creer_question(self.t1, f'F{i}')[0] for i in range(3)]
        self.dure = creer_question(self.t2, 'D1', difficulte='difficile')[0]
        self.proposee = creer_question(self.t1, 'IA en attente', statut='proposee', origine='ia')[0]
        self.rejetee = creer_question(self.t1, 'Rejetée', statut='rejetee')[0]

    def _demarrer(self, **corps):
        return self.alice.post('/api/quiz/demarrer/', corps, format='json')

    def test_seules_les_questions_validees_sont_tirees(self):
        for _ in range(3):      # tirage aléatoire : on répète
            ids = {q['id'] for q in self._demarrer(nombre_questions=50).json()['questions']}
            self.assertEqual(ids, {q.id for q in self.faciles} | {self.dure.id})

    def test_nombre_de_questions_borne(self):
        for demande, attendu in ((2, 2), (0, 1), (-5, 1), ('3', 3), (50, 4), (10 ** 6, 4)):
            with self.subTest(demande=demande):
                r = self._demarrer(nombre_questions=demande)
                self.assertEqual(r.status_code, 201)
                self.assertEqual(len(r.json()['questions']), attendu)
                # La session retient le nombre réellement servi, pas le nombre demandé.
                self.assertEqual(r.json()['session']['nombre_questions'], attendu)
                self.assertEqual(QuizReponse.objects.filter(session_id=r.json()['session']['id']).count(), attendu)

    def test_plafond_de_cinquante(self):
        for i in range(55):
            creer_question(self.t1, f'X{i}', fausses=())
        self.assertEqual(len(self._demarrer(nombre_questions=500).json()['questions']), 50)

    def test_dix_questions_par_defaut(self):
        for i in range(12):
            creer_question(self.t1, f'X{i}', fausses=())
        self.assertEqual(len(self._demarrer().json()['questions']), 10)

    def test_nombre_illisible_refuse(self):
        self.assertEqual(self._demarrer(nombre_questions='beaucoup').status_code, 400)
        self.assertEqual(QuizSession.objects.count(), 0)

    def test_filtres_theme_et_difficulte(self):
        r = self._demarrer(themes=[self.t2.id], nombre_questions=50).json()
        self.assertEqual([q['id'] for q in r['questions']], [self.dure.id])
        self.assertEqual(r['session']['themes_filtres'], str(self.t2.id))
        r = self._demarrer(difficulte='facile', nombre_questions=50).json()
        self.assertEqual({q['id'] for q in r['questions']}, {q.id for q in self.faciles})
        self.assertEqual(r['session']['difficulte_filtree'], 'facile')

    def test_aucune_question_disponible_pas_de_session(self):
        r = self._demarrer(themes=[self.t2.id], difficulte='facile')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(QuizSession.objects.count(), 0)


class RepondreEtTerminerTests(CasRoute):

    def setUp(self):
        super().setUp()
        theme = creer_theme()
        self.unique, self.u_ok, self.u_ko = creer_question(theme, 'Unique')
        self.multiple, self.m_ok, self.m_ko = creer_question(theme, 'Multiple', bonnes=('A', 'B'), fausses=('C',))
        self.vf, self.v_ok, self.v_ko = creer_question(theme, 'Vrai ou faux', bonnes=('Vrai',), fausses=('Faux',),
                                                       type='vrai_faux')
        self.sid = self.alice.post('/api/quiz/demarrer/', {'nombre_questions': 3}, format='json').json()['session']['id']
        # Une question hors de cette session.
        self.autre, self.a_ok, _ = creer_question(theme, 'Hors session')

    def _repondre(self, question, choix, **plus):
        return self.alice.post(f'/api/quiz/{self.sid}/repondre/',
                               {'question': question.id, 'reponses_choisies': choix, **plus}, format='json')

    def test_notation_ensemble_exact(self):
        cas = [
            (self.unique, self.u_ok, True),
            (self.unique, self.u_ko[:1], False),
            (self.unique, [], False),
            (self.unique, self.u_ok + self.u_ko[:1], False),        # la bonne + une fausse
            (self.multiple, self.m_ok, True),
            (self.multiple, list(reversed(self.m_ok)), True),       # l'ordre ne compte pas
            (self.multiple, [str(i) for i in self.m_ok], True),     # identifiants en texte
            (self.multiple, self.m_ok[:1], False),                  # réponse partielle
            (self.multiple, self.m_ok + self.m_ko, False),          # tout cocher
            (self.unique, self.a_ok, False),                        # bonne réponse d'une autre question
            (self.vf, self.v_ok, True),
            (self.vf, self.v_ko, False),
        ]
        for question, choix, attendu in cas:
            with self.subTest(question=question.enonce, choix=choix):
                # Une question ne reçoit qu'une réponse par session : session neuve par cas.
                self.sid = self.alice.post('/api/quiz/demarrer/', {'nombre_questions': 50},
                                           format='json').json()['session']['id']
                r = self._repondre(question, choix)
                self.assertEqual(r.status_code, 200)
                self.assertIs(r.json()['correcte'], attendu)
                self.assertIs(QuizReponse.objects.get(session_id=self.sid, question=question).correcte, attendu)

    def test_la_correction_n_arrive_qu_apres_la_reponse_et_pour_cette_question(self):
        r = self._repondre(self.unique, self.u_ko[:1], temps_ms=4200).json()
        self.assertEqual(r['question']['id'], self.unique.id)
        self.assertEqual({x['id'] for x in r['question']['reponses'] if x['correcte']}, set(self.u_ok))
        self.assertNotIn('Multiple', json.dumps(r))
        qr = QuizReponse.objects.get(session_id=self.sid, question=self.unique)
        self.assertEqual((qr.reponses_choisies, qr.temps_ms), (self.u_ko[:1], 4200))

    def test_question_hors_session_ou_choix_mal_forme(self):
        self.assertEqual(self._repondre(self.autre, self.a_ok).status_code, 404)
        self.assertEqual(self._repondre(self.unique, 'tout').status_code, 400)
        self.assertEqual(self._repondre(self.unique, {'id': self.u_ok[0]}).status_code, 400)
        self.assertFalse(QuizReponse.objects.filter(correcte=True).exists())

    def test_terminer_calcule_le_score_une_seule_fois(self):
        self._repondre(self.unique, self.u_ok)
        self._repondre(self.multiple, self.m_ok[:1])
        r = self.alice.post(f'/api/quiz/{self.sid}/terminer/')
        self.assertEqual(r.status_code, 200)
        # 1 bonne, 1 fausse, 1 sans réponse.
        self.assertEqual((r.json()['score'], r.json()['nombre_questions']), (1, 3))
        self.assertIsNotNone(r.json()['date_fin'])
        self.tache_analyse.delay.assert_called_once_with('alice@ssolab.local', self.sid)
        # Session close : plus de réponse, et terminer une seconde fois ne change rien.
        self.assertEqual(self._repondre(self.multiple, self.m_ok).status_code, 400)
        self.assertEqual(self._repondre(self.vf, self.v_ok).status_code, 400)
        r2 = self.alice.post(f'/api/quiz/{self.sid}/terminer/')
        self.assertEqual((r2.json()['score'], r2.json()['date_fin']), (1, r.json()['date_fin']))
        self.assertEqual(self.tache_analyse.delay.call_count, 1)
        self.assertEqual(QuizSession.objects.get().score, 1)

    def test_detail_d_une_session_terminee_avec_corrections(self):
        self._repondre(self.unique, self.u_ok)
        self.alice.post(f'/api/quiz/{self.sid}/terminer/')
        d = self.alice.get(f'/api/quiz/{self.sid}/').json()
        self.assertEqual(len(d['reponses_donnees']), 3)
        ligne = next(l for l in d['reponses_donnees'] if l['question']['id'] == self.unique.id)
        self.assertEqual((ligne['correcte'], ligne['reponses_choisies']), (True, self.u_ok))
        self.assertTrue(any(x['correcte'] for x in ligne['question']['reponses']))

    def test_entrees_mal_formees_refusees_proprement(self):
        """Corrigé le 2026-10-11 : ces entrées donnaient une erreur 500."""
        for temps in ('vite', -5, 1.5, True, 2 ** 31, [1], {'ms': 1}):
            with self.subTest(temps_ms=temps):
                self.assertEqual(self._repondre(self.unique, self.u_ok, temps_ms=temps).status_code, 400)
        # Refusée, la réponse n'est pas enregistrée.
        self.assertFalse(QuizReponse.objects.filter(correcte=True).exists())
        for question in ('abc', '', None, -1, 1.5, True, [self.unique.id], {'id': self.unique.id}):
            with self.subTest(question=question):
                r = self.alice.post(f'/api/quiz/{self.sid}/repondre/',
                                    {'question': question, 'reponses_choisies': []}, format='json')
                self.assertEqual(r.status_code, 400)
        for themes in (5, 'tous', {'id': 1}, True):
            with self.subTest(themes=themes):
                self.assertEqual(self.alice.post('/api/quiz/demarrer/', {'themes': themes}, format='json').status_code, 400)
        self.assertEqual(QuizSession.objects.count(), 1)

    def test_entrees_tolerees(self):
        # Ce que le frontend envoie réellement continue de passer.
        self.assertEqual(self._repondre(self.unique, self.u_ok, temps_ms=None).status_code, 200)
        self.assertEqual(QuizReponse.objects.get(session_id=self.sid, question=self.unique).temps_ms, 0)
        self.assertEqual(self._repondre(self.vf, self.v_ok, temps_ms='1500').status_code, 200)
        self.assertEqual(QuizReponse.objects.get(session_id=self.sid, question=self.vf).temps_ms, 1500)
        r = self.alice.post(f'/api/quiz/{self.sid}/repondre/',
                            {'question': str(self.multiple.id), 'reponses_choisies': self.m_ok}, format='json')
        self.assertEqual((r.status_code, r.json()['correcte']), (200, True))
        for themes in (None, [], ['abc']):
            self.assertEqual(self.alice.post('/api/quiz/demarrer/', {'themes': themes}, format='json').status_code, 201)

    def test_seconde_reponse_refusee_la_premiere_compte(self):
        premiere = self._repondre(self.unique, self.u_ko[:1], temps_ms=800)
        self.assertEqual(premiere.status_code, 200)
        # La correction vient d'être rendue : s'en servir pour re-répondre est refusé.
        bonnes = [x['id'] for x in premiere.json()['question']['reponses'] if x['correcte']]
        seconde = self._repondre(self.unique, bonnes, temps_ms=900)
        self.assertEqual(seconde.status_code, 409)
        self.assertNotIn('correcte', seconde.json())
        qr = QuizReponse.objects.get(session_id=self.sid, question=self.unique)
        self.assertEqual((qr.correcte, qr.reponses_choisies, qr.temps_ms), (False, self.u_ko[:1], 800))
        # Renvoi à l'identique (double clic) : refusé aussi, sans rien changer.
        self.assertEqual(self._repondre(self.unique, self.u_ko[:1], temps_ms=800).status_code, 409)
        # Les autres questions restent ouvertes, et le score ne compte que les premières réponses.
        self.assertEqual(self._repondre(self.multiple, self.m_ok).status_code, 200)
        self.assertEqual(self.alice.post(f'/api/quiz/{self.sid}/terminer/').json()['score'], 1)

    def test_une_reponse_vide_sans_temps_compte_aussi_comme_reponse(self):
        # Sinon : répondre « rien » pour lire la correction, puis répondre juste.
        r = self._repondre(self.unique, [])
        self.assertEqual((r.status_code, r.json()['correcte']), (200, False))
        self.assertEqual(self._repondre(self.unique, self.u_ok).status_code, 409)
        self.assertFalse(QuizReponse.objects.get(session_id=self.sid, question=self.unique).correcte)
        # Répondue, sa correction apparaît dans le détail de la session ouverte.
        lignes = {l['question']['id']: l for l in self.alice.get(f'/api/quiz/{self.sid}/').json()['reponses_donnees']}
        self.assertTrue(any(x.get('correcte') for x in lignes[self.unique.id]['question']['reponses']))


class BanqueDeQuestionsTests(CasRoute):

    def setUp(self):
        super().setUp()
        self.theme = creer_theme()

    def _corps(self, **plus):
        return {'theme': self.theme.id, 'enonce': 'Vitesse en ville ?', 'type': 'qcm_unique', 'difficulte': 'facile',
                'reponses': [{'texte': '50 km/h', 'correcte': True}, {'texte': '70 km/h', 'correcte': False}], **plus}

    def test_creation_avec_reponses_et_origine_imposee(self):
        r = self.admin.post('/api/questions/', self._corps(origine='ia', generation=999), format='json')
        self.assertEqual(r.status_code, 201)
        q = Question.objects.get()
        # Une saisie manuelle ne peut pas se faire passer pour une génération IA.
        self.assertEqual((q.origine, q.generation_id, q.statut), ('humaine', None, 'validee'))
        self.assertEqual(sorted(q.reponses.values_list('texte', 'correcte')), [('50 km/h', True), ('70 km/h', False)])

    def test_mise_a_jour_des_reponses_sans_toucher_celles_d_une_autre_question(self):
        self.admin.post('/api/questions/', self._corps(), format='json')
        q = Question.objects.get()
        gardee, retiree = q.reponses.order_by('id')
        autre, autre_ok, _ = creer_question(self.theme, 'Autre')
        r = self.admin.patch(f'/api/questions/{q.id}/', {'reponses': [
            {'id': gardee.id, 'texte': '50 km/h (agglomération)', 'correcte': True},
            {'texte': '30 km/h', 'correcte': False},
            # Identifiant d'une réponse d'une AUTRE question : ne doit pas la modifier.
            {'id': autre_ok[0], 'texte': 'détournée', 'correcte': False},
        ]}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(sorted(q.reponses.values_list('texte', flat=True)),
                         ['30 km/h', '50 km/h (agglomération)', 'détournée'])
        self.assertTrue(q.reponses.filter(id=gardee.id).exists())
        self.assertFalse(Reponse.objects.filter(id=retiree.id).exists())
        intacte = Reponse.objects.get(id=autre_ok[0])
        self.assertEqual((intacte.question_id, intacte.texte, intacte.correcte), (autre.id, 'Stop', True))

    def test_modifier_sans_reponses_les_conserve(self):
        self.admin.post('/api/questions/', self._corps(), format='json')
        q = Question.objects.get()
        self.assertEqual(self.admin.patch(f'/api/questions/{q.id}/', {'enonce': 'Reformulée'}, format='json').status_code, 200)
        self.assertEqual(q.reponses.count(), 2)

    def test_valider_rejeter_et_tirage(self):
        q, _, _ = creer_question(self.theme, 'Générée', statut='proposee', origine='ia')

        def tirables():
            r = self.alice.post('/api/quiz/demarrer/', {'nombre_questions': 50}, format='json')
            return [x['id'] for x in r.json().get('questions', [])]

        self.assertEqual(tirables(), [])
        r = self.admin.post(f'/api/questions/{q.id}/valider/')
        self.assertEqual((r.status_code, r.json()['statut'], r.json()['origine']), (200, 'validee', 'ia'))
        self.assertEqual(tirables(), [q.id])
        r = self.admin.post(f'/api/questions/{q.id}/rejeter/')
        self.assertEqual(r.json()['statut'], 'rejetee')
        self.assertEqual(tirables(), [])
        # Rejetée, elle reste en base (traçabilité).
        self.assertTrue(Question.objects.filter(pk=q.id).exists())

    def test_filtres_de_la_banque(self):
        creer_question(self.theme, 'A')
        creer_question(self.theme, 'B', statut='proposee')
        creer_question(creer_theme('Autre'), 'C')
        self.assertEqual([q['enonce'] for q in self.admin.get('/api/questions/?statut=proposee').json()], ['B'])
        self.assertEqual({q['enonce'] for q in self.admin.get(f'/api/questions/?theme={self.theme.id}').json()}, {'A', 'B'})

    def test_identifiant_de_theme_mal_forme_refuse_sans_erreur_500(self):
        creer_question(self.theme, 'A')
        for route, client in (('/api/questions/', self.admin), ('/api/fiches/', self.alice)):
            for valeur in ('abc', '1.5', '-1'):
                with self.subTest(route=route, valeur=valeur):
                    self.assertEqual(client.get(f'{route}?theme={valeur}').status_code, 400)
        for valeur in ('abc', '', True, {'id': 1}):
            with self.subTest(theme_id=valeur):
                r = self.admin.post('/api/generation-ia/lancer/',
                                    {'theme_id': valeur, 'difficulte': 'facile'}, format='json')
                self.assertEqual(r.status_code, 400)
        self.assertFalse(GenerationIA.objects.exists())

    def test_question_sans_bonne_reponse_refusee_a_l_enregistrement(self):
        for reponses in ([], [{'texte': 'a', 'correcte': False}, {'texte': 'b', 'correcte': False}],
                         [{'texte': 'a'}, {'texte': 'b'}]):
            with self.subTest(reponses=reponses):
                r = self.admin.post('/api/questions/', self._corps(reponses=reponses), format='json')
                self.assertEqual(r.status_code, 400)
                self.assertIn('reponses', r.json())
        self.assertEqual(Question.objects.count(), 0)

    def test_modification_qui_retire_toute_bonne_reponse_refusee(self):
        self.admin.post('/api/questions/', self._corps(), format='json')
        q = Question.objects.get()
        avant = sorted(q.reponses.values_list('texte', 'correcte'))
        for methode in ('patch', 'put'):
            corps = self._corps(reponses=[{'texte': 'x', 'correcte': False}])
            r = getattr(self.admin, methode)(f'/api/questions/{q.id}/', corps, format='json')
            self.assertEqual(r.status_code, 400, methode)
        self.assertEqual(sorted(q.reponses.values_list('texte', 'correcte')), avant)

    def test_reponse_unique_avec_plusieurs_bonnes_reponses_refusee(self):
        """Le quiz présente un QCM unique ou un vrai/faux en boutons radio : avec
        deux bonnes réponses, la question ne pourrait jamais être réussie."""
        deux_bonnes = [{'texte': 'a', 'correcte': True}, {'texte': 'b', 'correcte': True}]
        for type_question in ('qcm_unique', 'vrai_faux'):
            with self.subTest(type=type_question):
                r = self.admin.post('/api/questions/', self._corps(type=type_question, reponses=deux_bonnes),
                                    format='json')
                self.assertEqual(r.status_code, 400)
                self.assertIn('reponses', r.json())
        self.assertEqual(Question.objects.count(), 0)
        # Réponses multiples : deux bonnes réponses restent permises.
        r = self.admin.post('/api/questions/', self._corps(type='qcm_multiple', reponses=deux_bonnes), format='json')
        self.assertEqual(r.status_code, 201)
        q = Question.objects.get()
        # Changer seulement le type relit les réponses enregistrées.
        r = self.admin.patch(f'/api/questions/{q.id}/', {'type': 'qcm_unique'}, format='json')
        self.assertEqual(r.status_code, 400)
        q.refresh_from_db()
        self.assertEqual(q.type, 'qcm_multiple')
        # Une seule bonne réponse : le passage en réponse unique est accepté.
        r = self.admin.patch(f'/api/questions/{q.id}/', {'type': 'qcm_unique', 'reponses': [
            {'texte': 'a', 'correcte': True}, {'texte': 'b', 'correcte': False}]}, format='json')
        self.assertEqual(r.status_code, 200)
        q.refresh_from_db()
        self.assertEqual((q.type, q.reponses.filter(correcte=True).count()), ('qcm_unique', 1))

    def test_notation_d_une_question_deja_en_base_sans_bonne_reponse(self):
        """Lecture seule — ce que fait la notation si une telle question existe déjà
        (saisie avant le contrôle, ou ligne insérée directement) : aucune réponse
        cochée n'est jamais juste ; seul un envoi vide l'est, ce que l'interface
        ne permet pas (bouton « Valider » inactif sans sélection)."""
        ancienne, _, fausses = creer_question(self.theme, 'Sans bonne réponse', bonnes=())
        for choix, attendu in ((fausses[:1], False), (fausses, False), ([], True)):
            with self.subTest(choix=choix):
                sid = self.alice.post('/api/quiz/demarrer/', {'nombre_questions': 50}, format='json').json()['session']['id']
                r = self.alice.post(f'/api/quiz/{sid}/repondre/', {'question': ancienne.id, 'reponses_choisies': choix},
                                    format='json')
                self.assertEqual((r.status_code, r.json()['correcte']), (200, attendu))
        # La lecture ne l'a pas modifiée, et un admin peut toujours la valider ou la rejeter.
        self.assertFalse(ancienne.reponses.filter(correcte=True).exists())
        self.assertEqual(self.admin.post(f'/api/questions/{ancienne.id}/rejeter/').status_code, 200)


class ContenuAmorceTests(TestCase):
    """Questions d'amorçage : la base de test est construite par les migrations."""

    def test_question_du_panneau_de_danger_corrigee_a_l_installation(self):
        m = importlib.import_module('api.migrations.0010_corriger_question_panneau_danger')
        self.assertFalse(Question.objects.filter(enonce=m.ANCIEN_ENONCE).exists())
        q = Question.objects.get(enonce=m.NOUVEL_ENONCE)
        self.assertEqual(list(q.reponses.filter(correcte=True).values_list('texte', flat=True)), ['Vrai'])
        self.assertEqual(q.reponses.get(texte='Faux').explication, m.NOUVELLE_EXPLICATION_FAUX)

    def test_correction_sans_toucher_une_question_retouchee(self):
        m = importlib.import_module('api.migrations.0010_corriger_question_panneau_danger')
        Question.objects.all().delete()
        theme = creer_theme('Signalisation de test')
        ancienne, _, _ = creer_question(theme, m.ANCIEN_ENONCE, bonnes=('Vrai',), fausses=('Faux',), type='vrai_faux')
        Reponse.objects.filter(question=ancienne, texte='Faux').update(explication=m.ANCIENNE_EXPLICATION_FAUX)
        retouchee, _, _ = creer_question(theme, 'Énoncé retouché par un administrateur', bonnes=('Vrai',),
                                         fausses=('Faux',), type='vrai_faux')
        m.corriger(django_apps, None)
        ancienne.refresh_from_db()
        self.assertEqual(ancienne.enonce, m.NOUVEL_ENONCE)
        self.assertEqual(ancienne.reponses.get(texte='Faux').explication, m.NOUVELLE_EXPLICATION_FAUX)
        self.assertTrue(ancienne.reponses.get(texte='Vrai').correcte)
        retouchee.refresh_from_db()
        self.assertEqual(retouchee.enonce, 'Énoncé retouché par un administrateur')
        self.assertEqual(retouchee.reponses.get(texte='Faux').explication, 'piège : Faux')
        # Retour arrière : l'énoncé d'origine revient (0005 le retire par son énoncé).
        m.revenir(django_apps, None)
        ancienne.refresh_from_db()
        self.assertEqual(ancienne.enonce, m.ANCIEN_ENONCE)


class IllustrationsTests(CasRoute):
    """Fichiers dans `storage`, au nom de l'utilisateur (jeton transmis tel quel)."""

    def setUp(self):
        super().setUp()
        self.theme = creer_theme()
        self.depots, self.suppressions = [], []

        def post(url, headers=None, data=None, files=None, timeout=None):
            self.depots.append({'url': url, 'auth': headers['Authorization'], 'chemin': data['relative_path'],
                                'nom': files['file'][0], 'type': files['file'][2], 'timeout': timeout})
            return mock.Mock(status_code=201, json=lambda: {'relative_path': data['relative_path']})

        def delete(url, headers=None, timeout=None):
            self.suppressions.append((url, headers['Authorization']))
            return mock.Mock(status_code=204)

        self.http_post.side_effect = post
        self.http_delete.side_effect = delete

    def _image(self, nom='panneau.png'):
        return SimpleUploadedFile(nom, b'\x89PNG', content_type='image/png')

    def _creer_fiche(self, **plus):
        r = self.admin.post('/api/fiches/', {'theme': self.theme.id, 'titre': 'Fiche', 'contenu': 'texte', **plus},
                            format='multipart')
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def test_depot_au_nom_de_l_utilisateur_dans_le_partage_de_l_app(self):
        fiche = self._creer_fiche(illustration_file=self._image())
        depot, = self.depots
        self.assertEqual(depot['url'], 'http://storage.test/api/files/code-route/')
        self.assertEqual(depot['auth'], f'Bearer {self.admin.jeton}')
        self.assertRegex(depot['chemin'], r'^fiches/[0-9a-f]{32}-panneau\.png$')
        self.assertEqual((depot['nom'], depot['type']), ('panneau.png', 'image/png'))
        self.assertTrue(depot['timeout'])
        self.assertEqual(fiche['illustration_path'], depot['chemin'])
        self.assertNotIn('illustration_file', fiche)

    def test_remplacement_supprime_l_ancien_fichier(self):
        fiche = self._creer_fiche(illustration_file=self._image())
        ancien = fiche['illustration_path']
        r = self.admin.patch(f"/api/fiches/{fiche['id']}/", {'illustration_file': self._image('neuf.png')},
                             format='multipart')
        self.assertEqual(r.status_code, 200)
        self.assertNotEqual(r.json()['illustration_path'], ancien)
        self.assertEqual(self.suppressions,
                         [(f'http://storage.test/api/files/code-route/content/{ancien}', f'Bearer {self.admin.jeton}')])
        # Modifier le texte seul ne touche à aucun fichier.
        self.admin.patch(f"/api/fiches/{fiche['id']}/", {'titre': 'Autre titre'}, format='json')
        self.assertEqual((len(self.depots), len(self.suppressions)), (2, 1))

    def test_suppression_emporte_le_fichier_possede(self):
        fiche = self._creer_fiche(illustration_file=self._image())
        self.assertEqual(self.admin.delete(f"/api/fiches/{fiche['id']}/").status_code, 204)
        self.assertEqual(len(self.suppressions), 1)
        self.assertIn(fiche['illustration_path'], self.suppressions[0][0])

    def test_une_image_de_la_banque_partagee_n_est_jamais_supprimee(self):
        """`wikimedia/…` peut illustrer plusieurs fiches et questions : jamais possédée."""
        fiche = self._creer_fiche(illustration_path='wikimedia/stop.png', illustration_credit='CC BY-SA')
        self.assertEqual(self.depots, [])
        self.admin.patch(f"/api/fiches/{fiche['id']}/", {'illustration_file': self._image()}, format='multipart')
        autre = self._creer_fiche(illustration_path='wikimedia/stop.png')
        self.admin.delete(f"/api/fiches/{autre['id']}/")
        q, _, _ = creer_question(self.theme, illustration_path='wikimedia/stop.png')
        self.admin.delete(f'/api/questions/{q.id}/')
        self.assertEqual(self.suppressions, [])
        # Une question, elle, possède son image déposée.
        q, _, _ = creer_question(self.theme, illustration_path='questions/abc-x.png')
        self.admin.delete(f'/api/questions/{q.id}/')
        self.assertEqual(len(self.suppressions), 1)

    def test_lecture_de_l_illustration_d_une_fiche(self):
        sans = FicheCours.objects.create(theme=self.theme, titre='Sans image', contenu='x')
        self.assertEqual(self.alice.get(f'/api/fiches/{sans.id}/illustration/').status_code, 404)
        avec = FicheCours.objects.create(theme=self.theme, titre='Avec', contenu='x',
                                         illustration_path='fiches/abc-panneau.png')
        self.http_get.side_effect = None
        self.http_get.return_value = mock.Mock(status_code=200, iter_content=lambda chunk_size: [b'\x89PN', b'G'])
        r = self.alice.get(f'/api/fiches/{avec.id}/illustration/')
        self.assertEqual((r.status_code, r['Content-Type']), (200, 'image/png'))
        self.assertEqual(b''.join(r.streaming_content), b'\x89PNG')
        self.assertEqual(r['X-Content-Type-Options'], 'nosniff')
        appel = self.http_get.call_args
        self.assertEqual(appel.args[0], 'http://storage.test/api/files/code-route/content/fiches/abc-panneau.png')
        # C'est le jeton de la lectrice qui part vers storage, pas celui d'un admin.
        self.assertEqual(appel.kwargs['headers'], {'Authorization': f'Bearer {self.alice.jeton}'})

    def test_illustration_type_restreint_et_chemin_echappe(self):
        self.http_get.side_effect = None
        self.http_get.return_value = mock.Mock(status_code=200, iter_content=lambda chunk_size: [b'<x/>'])
        cas = (('fiches/abc-page.html', 'application/octet-stream', None),
               ('fiches/abc-dessin.svg', 'image/svg+xml', 'sandbox'))
        for chemin, type_attendu, csp in cas:
            fiche = FicheCours.objects.create(theme=self.theme, titre=chemin, contenu='x',
                                              illustration_path=chemin)
            r = self.alice.get(f'/api/fiches/{fiche.id}/illustration/')
            self.assertEqual((r.status_code, r['Content-Type']), (200, type_attendu), chemin)
            self.assertEqual(r['X-Content-Type-Options'], 'nosniff')
            self.assertEqual(r.get('Content-Security-Policy'), csp)
        fiche = FicheCours.objects.create(theme=self.theme, titre='Espace', contenu='x',
                                          illustration_path='fiches/abc-mon fichier%2F.png')
        self.alice.get(f'/api/fiches/{fiche.id}/illustration/')
        self.assertEqual(self.http_get.call_args.args[0],
                         'http://storage.test/api/files/code-route/content/fiches/abc-mon%20fichier%252F.png')

    def test_storage_en_panne_donne_502_et_non_500(self):
        avec = FicheCours.objects.create(theme=self.theme, titre='Avec', contenu='x',
                                         illustration_path='fiches/abc-panneau.png')
        q, _, _ = creer_question(self.theme, illustration_path='questions/abc-x.png')
        self.http_get.side_effect = None
        self.http_get.return_value = mock.Mock(status_code=500)
        for url in (f'/api/fiches/{avec.id}/illustration/', f'/api/questions/{q.id}/illustration/'):
            r = self.alice.get(url)
            self.assertEqual(r.status_code, 502, url)
            self.assertEqual(r.json(), {'detail': 'Illustration indisponible.'})
        self.http_get.side_effect = requests.ConnectionError('injoignable')
        self.assertEqual(self.alice.get(f'/api/fiches/{avec.id}/illustration/').status_code, 502)

    def test_un_chemin_d_illustration_hors_du_partage_est_refuse(self):
        for chemin in ('../autre-app/x.png', 'wikimedia/../../x.png', '/x.png', 'wikimedia//x.png',
                       'wikimedia/x.png?y=1', 'wikimedia/x.png#y', 'wikimedia/%2e%2e/x.png', 'wikimedia\\x.png'):
            r = self.admin.post('/api/fiches/', {'theme': self.theme.id, 'titre': 'F', 'contenu': 't',
                                                  'illustration_path': chemin}, format='multipart')
            self.assertEqual(r.status_code, 400, chemin)
            self.assertIn('illustration_path', r.json(), chemin)
        self.assertFalse(FicheCours.objects.exists())
        q, _, _ = creer_question(self.theme, illustration_path='questions/abc-x.png')
        r = self.admin.patch(f'/api/questions/{q.id}/', {'illustration_path': '../x.png'}, format='json')
        self.assertEqual(r.status_code, 400)
        q.refresh_from_db()
        self.assertEqual(q.illustration_path, 'questions/abc-x.png')
        self.assertEqual(self.depots, [])
        # Un chemin de la banque partagée reste accepté.
        self._creer_fiche(illustration_path='wikimedia/France_road_sign_AB4.svg')

    def test_banque_d_images_disponibles(self):
        manifeste = [{'relative_path': 'wikimedia/stop.png', 'nom': 'Stop', 'credit': 'CC'}]
        self.http_get.side_effect = None
        self.http_get.return_value = mock.Mock(
            status_code=200, iter_content=lambda chunk_size: [json.dumps(manifeste).encode()])
        self.assertEqual(self.admin.get('/api/illustrations-disponibles/').json(), manifeste)
        self.assertTrue(self.http_get.call_args.args[0].endswith('/content/wikimedia/manifest.json'))
        # Manifeste absent ou storage en panne : liste vide, pas une erreur.
        self.http_get.return_value = mock.Mock(status_code=404)
        self.assertEqual(self.admin.get('/api/illustrations-disponibles/').json(), [])
        self.http_get.side_effect = requests.ConnectionError('injoignable')
        self.assertEqual(self.admin.get('/api/illustrations-disponibles/').json(), [])

    def test_erreurs_de_storage(self):
        self.http_post.side_effect = None
        self.http_post.return_value = mock.Mock(status_code=403, text='interdit')
        with self.assertRaises(storage_client.StorageClientError):
            storage_client.upload('Bearer x', 'fiches/a.png', self._image(), 'a.png')
        self.http_post.side_effect = requests.Timeout('trop long')
        with self.assertRaises(storage_client.StorageClientError):
            storage_client.upload('Bearer x', 'fiches/a.png', self._image(), 'a.png')
        self.http_delete.side_effect = None
        self.http_delete.return_value = mock.Mock(status_code=404)      # déjà supprimé : toléré
        storage_client.delete('Bearer x', 'fiches/a.png')
        self.http_delete.return_value = mock.Mock(status_code=500)
        with self.assertRaises(storage_client.StorageClientError):
            storage_client.delete('Bearer x', 'fiches/a.png')


class AnalyseDesResultatsTests(CasRoute):
    """Tâche Celery de fin de quiz, jouée en appel direct (sans courtier)."""

    def setUp(self):
        super().setUp()
        self.signal, self.prio = creer_theme('Signalisation'), creer_theme('Priorités', 1)
        self.questions = [creer_question(self.signal, f'S{i}') for i in range(3)] + [creer_question(self.prio, 'P0')]

    def _jouer(self, c, bonnes):
        """Quiz complet : répond juste aux questions dont l'énoncé est dans `bonnes`.
        Rend l'identifiant de la session."""
        sid = c.post('/api/quiz/demarrer/', {'nombre_questions': 50}, format='json').json()['session']['id']
        for q, ok, ko in self.questions:
            c.post(f'/api/quiz/{sid}/repondre/',
                   {'question': q.id, 'reponses_choisies': ok if q.enonce in bonnes else ko[:1]}, format='json')
        c.post(f'/api/quiz/{sid}/terminer/')
        return sid

    def _message_envoye(self):
        (corps,) = self.reseau.messages_envoyes()
        return corps['messages'][1]['content']

    def test_sans_reponse_pas_d_analyse(self):
        tasks.analyser_resultats('alice@ssolab.local')
        self.assertEqual(AnalyseIA.objects.count(), 0)

    def test_le_sub_de_l_eleve_est_memorise_sur_la_session(self):
        sid = self._jouer(self.alice, {'S0'})
        self.assertEqual(QuizSession.objects.get(pk=sid).utilisateur_sub, 'sub-alice')
        self.tache_analyse.delay.assert_called_with('alice@ssolab.local', sid)
        # Session commencée avant le déploiement (sans sub) : l'élève le donne en terminant.
        session = QuizSession.objects.create(utilisateur_email='alice@ssolab.local')
        self.alice.post(f'/api/quiz/{session.id}/terminer/')
        self.assertEqual(QuizSession.objects.get(pk=session.id).utilisateur_sub, 'sub-alice')

    def test_statistiques_par_theme_et_repli_ia_pas_activee(self):
        sid = self._jouer(self.alice, {'S0'})
        self._jouer(self.bob, {'S0', 'S1', 'S2', 'P0'})        # ne doit pas entrer dans le bilan d'Alice
        reseau = self.reseau_ia(hub=[hub_409('not_ready')])
        tasks.analyser_resultats('Alice@SSOLAB.local', sid)
        analyse = AnalyseIA.objects.get()
        self.assertEqual(analyse.contenu, {
            'stats_par_theme': {
                'Signalisation': {'total': 3, 'correctes': 1, 'taux_reussite': 33},
                'Priorités': {'total': 1, 'correctes': 0, 'taux_reussite': 0},
            },
            'erreur_ia': {'code': 'ai_not_ready',
                          'detail': "L'IA de cette application n'est pas activée pour votre compte.",
                          'manage_url': '/oauth-hub/ai?app=code-route',
                          'manage_label': "Activer l'IA de cette application"},
        })
        self.assertIn("activez l'IA de cette application", analyse.resume_texte)
        self.assertEqual(reseau.vers('modal'), [])

    def test_session_non_terminee_exclue_du_bilan(self):
        """Lot 3 : un quiz abandonné (jamais terminé) n'entre pas dans les statistiques,
        ni ses réponses données, ni ses questions restées sans réponse."""
        sid = self._jouer(self.alice, {'S0'})
        ouverte = self.alice.post('/api/quiz/demarrer/', {'nombre_questions': 50}, format='json').json()['session']['id']
        q, ok, _ = self.questions[3]                       # P0 répondue juste, le reste sans réponse
        self.alice.post(f'/api/quiz/{ouverte}/repondre/', {'question': q.id, 'reponses_choisies': ok}, format='json')
        self.assertIsNone(QuizSession.objects.get(pk=ouverte).date_fin)
        self.reseau_ia(hub=[hub_409('not_ready')])
        tasks.analyser_resultats('alice@ssolab.local', sid)
        self.assertEqual(AnalyseIA.objects.get().contenu['stats_par_theme'], {
            'Signalisation': {'total': 3, 'correctes': 1, 'taux_reussite': 33},
            'Priorités': {'total': 1, 'correctes': 0, 'taux_reussite': 0},
        })

    def test_seulement_une_session_ouverte_pas_d_analyse(self):
        ouverte = self.alice.post('/api/quiz/demarrer/', {'nombre_questions': 50}, format='json').json()['session']['id']
        q, _, ko = self.questions[0]
        self.alice.post(f'/api/quiz/{ouverte}/repondre/', {'question': q.id, 'reponses_choisies': ko[:1]}, format='json')
        tasks.analyser_resultats('alice@ssolab.local')
        self.assertEqual(AnalyseIA.objects.count(), 0)

    def test_diagnostic_paye_par_l_eleve_et_contexte_transmis(self):
        sid = self._jouer(self.alice, {'S0', 'S1'})
        reseau = self.reseau_ia(modal=[modal_json({
            'points_forts': [], 'points_faibles': ['Priorités'], 'plan_revision': [],
            'fiches_a_relire': [], 'resume': 'Bravo, continuez.'})])
        tasks.analyser_resultats('alice@ssolab.local', sid)
        analyse = AnalyseIA.objects.get()
        self.assertEqual(analyse.resume_texte, 'Bravo, continuez.')
        self.assertEqual(analyse.contenu['diagnostic']['points_faibles'], ['Priorités'])
        self.assertEqual(analyse.contenu['stats_par_theme']['Signalisation']['taux_reussite'], 67)
        self.assertNotIn('erreur_ia', analyse.contenu)
        # Qui paie : l'élève (sub mémorisé), par le compte de service — jamais un jeton.
        (_, _, kw), = reseau.vers('hub')
        self.assertEqual(kw['json'], {'on_behalf_of': 'sub-alice'})
        self.assertEqual(kw['headers'], {'Authorization': 'Bearer jeton-du-service'})
        (_, _, kw), = reseau.vers('keycloak')
        self.assertEqual((kw['data']['grant_type'], kw['data']['client_id']),
                         ('client_credentials', 'code-route-admin'))
        # Réponse JSON structurée demandée au modèle.
        (corps,) = reseau.messages_envoyes()
        self.assertEqual(corps['response_format']['type'], 'json_schema')
        self.assertNotIn('model', corps)
        message = self._message_envoye()
        self.assertIn('- Signalisation : 2/3 bonnes réponses (67%)', message)
        # Les questions ratées, avec le piège de la réponse choisie — pas les réussies.
        self.assertIn('« S2 » — piège : piège : Cédez', message)
        self.assertIn('« P0 »', message)
        self.assertNotIn('« S0 »', message)
        # Rendu par « Mon bilan ».
        self.assertEqual(self.alice.get('/api/mon-bilan/').json()['resume_texte'], 'Bravo, continuez.')

    def test_sans_sub_memorise_aucun_appel(self):
        """Tâche mise en file avant le déploiement (sans identifiant de session), ou
        identifiant de la session d'un autre : personne à faire payer, repli sans appel."""
        sid_alice = self._jouer(self.alice, set())
        self._jouer(self.bob, set())
        for email, args in (('alice@ssolab.local', ()), ('bob@ssolab.local', (sid_alice,))):
            with self.subTest(email=email, args=args):
                reseau = self.reseau_ia(modal=[modal_json({'resume': 'x'})])
                tasks.analyser_resultats(email, *args)
                self.assertEqual(reseau.appels, [])
                analyse = AnalyseIA.objects.get(utilisateur_email=email)
                self.assertEqual(analyse.contenu['erreur_ia']['code'], 'ai_not_ready')

    def test_panne_de_l_ia_le_bilan_existe_quand_meme(self):
        sid = self._jouer(self.alice, set())
        for rep, code in ((Rep(503), 'ai_warming'), (modal_json('pas du json'), 'ai_bad_response'),
                          (modal_json({'resume': 'x'}, finish='length'), 'ai_bad_response'),
                          (Rep(401), 'ai_unavailable')):
            with self.subTest(code=code):
                AnalyseIA.objects.all().delete()
                self.reseau_ia(modal=[rep])
                tasks.analyser_resultats('alice@ssolab.local', sid)
                analyse = AnalyseIA.objects.get()
                self.assertIn("n'a pas pu être générée", analyse.resume_texte)
                self.assertNotIn('diagnostic', analyse.contenu)
                self.assertEqual(analyse.contenu['erreur_ia']['code'], code)
                self.assertNotIn('manage_url', analyse.contenu['erreur_ia'])

    def test_ia_en_construction_l_eleve_voit_l_etat_et_le_bon_lien(self):
        """I3 v7 : l'état de l'activation (`building`, `error`) est gardé avec l'analyse, et
        « Mon bilan » rend la phrase et le texte du lien qui lui correspondent."""
        sid = self._jouer(self.alice, set())
        for state, label in (('building', 'Suivre la construction'),
                             ('error', "Voir l'erreur et relancer")):
            with self.subTest(state=state):
                AnalyseIA.objects.all().delete()
                self.reseau_ia(hub=[hub_409('not_ready', state=state)])
                tasks.analyser_resultats('alice@ssolab.local', sid)
                erreur = AnalyseIA.objects.get().contenu['erreur_ia']
                self.assertEqual((erreur['code'], erreur['state'], erreur['manage_label']),
                                 ('ai_not_ready', state, label))
                self.assertEqual(erreur['manage_url'], '/oauth-hub/ai?app=code-route')
                rendu = self.alice.get('/api/mon-bilan/').json()['contenu']['erreur_ia']
                self.assertEqual(rendu, erreur)

    def test_budget_l_eleve_est_envoye_vers_sa_consommation(self):
        sid = self._jouer(self.alice, set())
        self.reseau_ia(hub=[hub_409('budget_reached')])
        tasks.analyser_resultats('alice@ssolab.local', sid)
        erreur = self.alice.get('/api/mon-bilan/').json()['contenu']['erreur_ia']
        self.assertEqual(erreur, {'code': 'ai_budget',
                                  'detail': "Crédit Modal du mois presque épuisé : l'IA reprend le mois prochain.",
                                  'manage_url': '/oauth-hub/keys',
                                  'manage_label': 'Voir ma consommation Modal'})

    def test_analyse_enregistree_avant_v7_rendue_comme_une_neuve(self):
        """Une analyse v6 (sans `manage_label`, budget vers « Mes IA ») est rendue avec la
        phrase, le lien et le texte du lien d'aujourd'hui ; un code inconnu ne casse rien."""
        cas = [
            ({'code': 'ai_not_ready', 'detail': 'ancienne phrase', 'manage_url': '/oauth-hub/ai?app=code-route'},
             {'code': 'ai_not_ready',
              'detail': "L'IA de cette application n'est pas activée pour votre compte.",
              'manage_url': '/oauth-hub/ai?app=code-route',
              'manage_label': "Activer l'IA de cette application"}),
            ({'code': 'ai_budget', 'detail': 'x', 'manage_url': '/oauth-hub/ai?app=code-route'},
             {'code': 'ai_budget',
              'detail': "Crédit Modal du mois presque épuisé : l'IA reprend le mois prochain.",
              'manage_url': '/oauth-hub/keys', 'manage_label': 'Voir ma consommation Modal'}),
            ({'code': 'ai_warming', 'detail': 'x'},
             {'code': 'ai_warming', 'detail': 'Le modèle démarre, réessayez dans une minute.'}),
            ({'code': 'ai_inconnu', 'detail': 'x'}, None),
            ({'code': 42}, None),
        ]
        for stocke, attendu in cas:
            with self.subTest(stocke=stocke):
                AnalyseIA.objects.all().delete()
                AnalyseIA.objects.create(utilisateur_email='alice@ssolab.local', resume_texte='r',
                                         contenu={'stats_par_theme': {}, 'erreur_ia': stocke})
                r = self.alice.get('/api/mon-bilan/')
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.json()['contenu']['erreur_ia'], attendu)

    def test_questions_ratees_bornees_aux_plus_recentes(self):
        self.questions = [creer_question(self.signal, f'N{i:02d}') for i in range(20)]
        sid = self._jouer(self.alice, set())
        self.reseau_ia(modal=[modal_json({'points_forts': [], 'points_faibles': [], 'plan_revision': [],
                                          'fiches_a_relire': [], 'resume': 'ok'})])
        tasks.analyser_resultats('alice@ssolab.local', sid)
        self.assertEqual(self._message_envoye().count('— piège :'), tasks.NB_QUESTIONS_RATEES_CONTEXTE)


class GenerationDeQuestionsTests(CasRoute):
    """Tâche Celery de génération : jamais de question IA servie sans validation humaine."""

    PRODUCTION = {'questions': [
        {'enonce': 'Nouvelle 1', 'type': 'qcm_unique', 'explication_generale': 'parce que',
         'reponses': [{'texte': 'oui', 'correcte': True, 'explication': None}, {'texte': 'non', 'correcte': False}]},
        {'enonce': 'Sans bonne réponse', 'reponses': [{'texte': 'a', 'correcte': False}]},
        {'enonce': 'Sans réponse du tout'},
        {'enonce': 'Nouvelle 2', 'type': 'vrai_faux', 'reponses': [{'texte': 'vrai', 'correcte': True}]},
    ]}

    def setUp(self):
        super().setUp()
        self.theme = creer_theme()
        self.exemple, _, _ = creer_question(self.theme, 'Exemple validé', explication_generale='règle')
        creer_question(self.theme, 'Exemple difficile', difficulte='difficile')
        creer_question(self.theme, 'Exemple non validé', statut='proposee')
        creer_question(creer_theme('Autre'), 'Exemple autre thème')

    def _generation(self, **plus):
        plus.setdefault('owner_sub', 'sub-admin')
        return GenerationIA.objects.create(theme=self.theme, difficulte='facile', nombre_demande=4, **plus)

    def _ia_repond(self, objet, **kw):
        return self.reseau_ia(modal=[modal_json(objet, **kw)])

    def test_lancement_borne_et_tache_envoyee(self):
        url = '/api/generation-ia/lancer/'
        self.assertEqual(self.admin.post(url, {'theme_id': 999999, 'difficulte': 'facile'}, format='json').status_code, 404)
        self.assertEqual(self.admin.post(url, {'theme_id': self.theme.id, 'difficulte': 'expert'}, format='json').status_code, 400)
        self.assertEqual(self.admin.post(url, {'theme_id': self.theme.id, 'difficulte': 'facile',
                                               'nombre_demande': 'plein'}, format='json').status_code, 400)
        self.tache_generation.delay.assert_not_called()
        self.assertEqual(GenerationIA.objects.count(), 0)
        self.reseau_ia()
        for demande, attendu in ((3, 3), (0, 1), (500, 20), (None, 5)):
            # `deepsearch` (retiré, D5) : accepté et ignoré.
            corps = {'theme_id': self.theme.id, 'difficulte': 'moyen', 'deepsearch': True}
            if demande is not None:
                corps['nombre_demande'] = demande
            r = self.admin.post(url, corps, format='json')
            self.assertEqual((r.status_code, r.json()['nombre_demande'], r.json()['statut'], r.json()['deepsearch']),
                             (201, attendu, 'en_cours', False))
            self.tache_generation.delay.assert_called_with(r.json()['id'])
            # Qui paie : l'administrateur qui lance, mémorisé pour la tâche.
            self.assertEqual(GenerationIA.objects.get(pk=r.json()['id']).owner_sub, 'sub-admin')
        self.assertEqual(self.reseau.vers('modal'), [])          # vérification sans appel au modèle

    def test_sans_exemple_valide_pas_d_appel_a_l_ia(self):
        reseau = self._ia_repond(self.PRODUCTION)
        g = GenerationIA.objects.create(theme=self.theme, difficulte='moyen', nombre_demande=3, owner_sub='sub-admin')
        tasks.generer_questions(g.id)
        g.refresh_from_db()
        self.assertEqual((g.statut, g.erreur_code), ('erreur', ''))
        self.assertIn('amorçage manuel', g.erreur_message)
        self.assertEqual(reseau.appels, [])

    def test_questions_produites_proposees_jamais_validees(self):
        reseau = self._ia_repond(self.PRODUCTION)
        g = self._generation()
        tasks.generer_questions(g.id)
        g.refresh_from_db()
        self.assertEqual((g.statut, g.nombre_genere, g.modele, g.erreur_message, g.erreur_code),
                         ('terminee', 2, tasks.MODELE_IA, '', ''))
        # Qui paie : l'administrateur qui a lancé la génération (sub mémorisé).
        (_, _, kw), = reseau.vers('hub')
        self.assertEqual(kw['json'], {'on_behalf_of': 'sub-admin'})
        self.assertEqual(kw['headers'], {'Authorization': 'Bearer jeton-du-service'})
        produites = Question.objects.filter(generation=g).order_by('id')
        self.assertEqual([q.enonce for q in produites], ['Nouvelle 1', 'Nouvelle 2'])
        for q in produites:
            self.assertEqual((q.origine, q.statut, q.theme_id, q.difficulte), ('ia', 'proposee', self.theme.id, 'facile'))
        self.assertEqual(list(produites[0].reponses.order_by('id').values_list('texte', 'correcte', 'explication')),
                         [('oui', True, ''), ('non', False, '')])
        # L'échantillon : seulement le validé du même thème et de la même difficulté.
        self.assertIn('« Exemple validé »', g.prompt_utilise)
        self.assertIn('Stop [correcte]', g.prompt_utilise)
        for absent in ('Exemple difficile', 'Exemple non validé', 'Exemple autre thème'):
            self.assertNotIn(absent, g.prompt_utilise)
        # Aucune n'entre dans un quiz avant validation humaine.
        tirees = self.alice.post('/api/quiz/demarrer/', {'themes': [self.theme.id], 'difficulte': 'facile',
                                                         'nombre_questions': 50}, format='json').json()['questions']
        self.assertEqual([q['id'] for q in tirees], [self.exemple.id])
        # Le suivi rend les questions produites à l'administrateur.
        suivi = self.admin.get(f'/api/generation-ia/{g.id}/statut/').json()
        self.assertEqual((suivi['statut'], len(suivi['questions']), suivi['manage_url']), ('terminee', 2, None))

    def test_rien_d_exploitable(self):
        self._ia_repond({'questions': self.PRODUCTION['questions'][1:3]})
        g = self._generation()
        tasks.generer_questions(g.id)
        g.refresh_from_db()
        self.assertEqual((g.statut, g.nombre_genere), ('erreur', 0))
        self.assertIn('aucune question exploitable', g.erreur_message)
        self.assertEqual(Question.objects.filter(origine='ia').count(), 0)

    def test_reponse_unique_avec_plusieurs_bonnes_reponses_ecartee(self):
        """Filtre de la PR #5, conservé avec l'IA du lab."""
        deux_bonnes = [{'texte': 'a', 'correcte': True}, {'texte': 'b', 'correcte': True}]
        self._ia_repond({'questions': [
            {'enonce': 'Unique à deux bonnes', 'type': 'qcm_unique', 'reponses': deux_bonnes},
            {'enonce': 'Vrai-faux à deux bonnes', 'type': 'vrai_faux', 'reponses': deux_bonnes},
            {'enonce': 'Sans type, deux bonnes', 'reponses': deux_bonnes},
            {'enonce': 'Multiple à deux bonnes', 'type': 'qcm_multiple', 'reponses': deux_bonnes},
        ]})
        g = self._generation()
        tasks.generer_questions(g.id)
        g.refresh_from_db()
        self.assertEqual((g.statut, g.nombre_genere), ('terminee', 1))
        self.assertEqual(list(Question.objects.filter(generation=g).values_list('enonce', 'type')),
                         [('Multiple à deux bonnes', 'qcm_multiple')])

    def test_echec_de_l_ia_enregistre_son_code(self):
        cas = [
            ({'hub': [hub_409('not_ready')]}, 'ai_not_ready', '/oauth-hub/ai?app=code-route'),
            ({'hub': [hub_409('budget_reached')]}, 'ai_budget', '/oauth-hub/keys'),
            ({'hub': [Rep(403, {'code': 'forbidden'})]}, 'ai_not_allowed', None),
            ({'modal': [Rep(503)]}, 'ai_warming', None),
            ({'modal': [requests.Timeout('https://faux--code-route-chat.modal.run lent')]}, 'ai_timeout', None),
            ({'modal': [Rep(401)]}, 'ai_unavailable', None),
            ({'modal': [modal_json('Voici vos questions : …')]}, 'ai_bad_response', None),
            ({'modal': [modal_json(self.PRODUCTION, finish='length')]}, 'ai_bad_response', None),
            ({'modal': [modal_json({'pas_de_questions': 1})]}, 'ai_bad_response', None),
        ]
        for files, code, manage_url in cas:
            with self.subTest(code=code):
                self.reseau_ia(**files)
                g = self._generation()
                tasks.generer_questions(g.id)
                g.refresh_from_db()
                self.assertEqual((g.statut, g.erreur_code), ('erreur', code))
                self.assertIn('Exemple validé', g.prompt_utilise)
                suivi = self.admin.get(f'/api/generation-ia/{g.id}/statut/').json()
                self.assertEqual((suivi['erreur_code'], suivi['manage_url']), (code, manage_url))
                self.assertNotIn('modal.run', suivi['erreur_message'])
        self.assertEqual(Question.objects.filter(origine='ia').count(), 0)

    def test_echec_pendant_la_construction_garde_l_etat(self):
        """I3 v7 : l'état de l'activation est gardé (`erreur_etat`) et le suivi rend le corps
        `ai_*` complet (`erreur_ia`) : phrase et texte du lien de cet état."""
        for state, label in (('building', 'Suivre la construction'), ('outdated', "Mettre à jour l'IA"),
                             ('ready', "Activer l'IA de cette application")):   # hors liste ⇒ sans état
            with self.subTest(state=state):
                self.reseau_ia(hub=[hub_409('not_ready', state=state)])
                g = self._generation()
                tasks.generer_questions(g.id)
                g.refresh_from_db()
                attendu = '' if state == 'ready' else state
                self.assertEqual((g.statut, g.erreur_code, g.erreur_etat), ('erreur', 'ai_not_ready', attendu))
                suivi = self.admin.get(f'/api/generation-ia/{g.id}/statut/').json()
                self.assertEqual(suivi['erreur_ia']['manage_label'], label)
                self.assertEqual(suivi['erreur_ia'].get('state'), attendu or None)
                self.assertEqual(suivi['erreur_message'], suivi['erreur_ia']['detail'])
                self.assertEqual(suivi['manage_url'], '/oauth-hub/ai?app=code-route')
                liste = self.admin.get('/api/generation-ia/').json()
                ligne = next(x for x in (liste['results'] if isinstance(liste, dict) else liste) if x['id'] == g.id)
                self.assertEqual(ligne['erreur_ia'], suivi['erreur_ia'])

    def test_generation_reussie_sans_erreur_ia(self):
        self._ia_repond(self.PRODUCTION)
        g = self._generation()
        tasks.generer_questions(g.id)
        suivi = self.admin.get(f'/api/generation-ia/{g.id}/statut/').json()
        self.assertEqual((suivi['statut'], suivi['erreur_ia'], suivi['manage_url']), ('terminee', None, None))

    def test_generation_sans_lanceur_connu_aucun_appel(self):
        """Lancée avant le déploiement (pas de `owner_sub`) : personne à faire payer."""
        reseau = self._ia_repond(self.PRODUCTION)
        g = self._generation(owner_sub='')
        tasks.generer_questions(g.id)
        g.refresh_from_db()
        self.assertEqual((g.statut, g.erreur_code), ('erreur', 'ai_not_ready'))
        self.assertEqual(reseau.appels, [])

    def test_reponse_de_forme_inattendue_ne_laisse_pas_la_generation_en_cours(self):
        """Corrigé le 2026-10-11 : une exception dans la tâche laissait « en_cours » pour toujours."""
        formes = [
            {'questions': ['Une question en texte libre']},
            {'questions': [{'enonce': 'x', 'reponses': 'oui'}]},
            {'questions': [{'enonce': 'x', 'reponses': [{'texte': None, 'correcte': True}]}]},
            # La première est bonne, la seconde casse : rien du lot n'est gardé.
            {'questions': [self.PRODUCTION['questions'][0], 'cassée']},
        ]
        for forme in formes:
            with self.subTest(forme=forme):
                self._ia_repond(forme)
                g = self._generation()
                tasks.generer_questions(g.id)
                g.refresh_from_db()
                self.assertEqual((g.statut, g.nombre_genere, g.erreur_code), ('erreur', 0, 'ai_bad_response'))
                self.assertIn('forme inattendue', g.erreur_message)
                self.assertEqual(Question.objects.filter(origine='ia').count(), 0)
        # Pas un objet, ou `questions` qui n'est pas une liste : refusé dès la lecture.
        for forme in (['pas', 'un', 'objet'], {'questions': {'enonce': "un objet au lieu d'une liste"}}):
            with self.subTest(forme=forme):
                self._ia_repond(forme)
                g = self._generation()
                tasks.generer_questions(g.id)
                g.refresh_from_db()
                self.assertEqual((g.statut, g.erreur_code), ('erreur', 'ai_bad_response'))
