# Feuille de route — code-route

Ce fichier est lu par une machine : `validate-app.sh` refuse de déployer s'il manque ou s'il ne
contient aucun lot au format ci-dessous, et `app-test.sh` lit la commande de test. Garder les titres
tels quels.

App livrée avant l'obligation de feuille de route : le Lot 1 résume l'existant. Les lots suivants
viennent de l'analyse du 2026-10-31 ; la vue d'ensemble est dans `to_do_global.md`, à la racine du
dépôt du lab. Légende : [C] constaté, [D] déduit.

## Commande de test
python manage.py test

## Lot 1 — Existant : fiches, quiz, bilan, génération de questions   ·   statut : livré
**Objectif :** apprentissage du code de la route : fiches, quiz par thème, bilan personnel,
génération de questions par Mistral (worker Celery et Redis) — *Mistral remplacé le 2026-12-12 par
l'IA du lab (Modal, compte de chaque utilisateur), voir Lot 5.*
**Tâches :**
- [x] Fonctionnalités en service ; correctifs du chantier tests (corrections lisibles pendant un quiz, double réponse, entrées mal formées)
- [x] Reprise du quiz à la première question sans réponse (`10374c6`)
**Tests à passer avant de clore le lot :**
- [x] ≈ 90 tests backend (`backend/api/tests/`) ; `cloisonnement.spec.ts` identique au gabarit
**Vérifié le :** 2026-10-31 — relevé par lecture (version en service = `10374c6`), tests non rejoués.

## Lot 2 — Vérification en navigateur du correctif du quiz   ·   statut : livré
**Objectif :** prouver `10374c6`. Le rapport le dit « non vérifié en navigateur, ni par un build ».
**Tâches :**
- [x] Jouer dans `lab-runner`, avec `e2e_member`, les scénarios du troisième tour de `chantiers/tests/rapports/route-robot.md`
**Tests à passer avant de clore le lot :**
- [x] Les scénarios passent ; un quiz interrompu reprend à la première question sans réponse ; une erreur d'API s'affiche
**Vérifié le :** 2026-12-20 — version en service `0242772`, Chromium de `lab-runner`, `e2e_member`, API réelle. Les huit
scénarios passent (18 contrôles) : parcours normal (un `GET` de la session à l'ouverture, un `repondre/` par question) ;
F5 sur la question 2 → « Question 2 / 3 », rien de coché ; F5 pendant une correction → question suivante ; F5 tout
répondu → « Quiz terminé », score sur 3 ; deux onglets → `409` puis `GET` de la session, l'onglet passe à la question 2
sans message ; hors connexion → bandeau sous « Valider », bouton réactivé, puis correction et bandeau retiré une fois en
ligne ; bandeau lisible en thème sombre (`--danger-tint`/`--danger`) ; double clic → un seul `repondre/` ; correction
détaillée inchangée.

## Lot 3 — Sessions abandonnées dans le bilan   ·   statut : livré
**Objectif :** une session non terminée comptait comme des échecs dans « Mon bilan ». Décision du propriétaire
(2026-12-20) : **exclure** les sessions non terminées.
**Tâches :**
- [x] `analyser_resultats` (`api/tasks.py`) ne lit que les réponses des sessions terminées (`date_fin` posée)
**Tests à passer avant de clore le lot :**
- [x] `test_session_non_terminee_exclue_du_bilan`, `test_seulement_une_session_ouverte_pas_d_analyse` (`test_metier.py`)
**Vérifié le :** 2026-12-20 — 172 tests backend verts (`chantiers/tests/essai.sh`, base jetable).

## Lot 4 — Gabarit front, documentation et chemin à portes   ·   statut : en cours
**Objectif :** même comportement que le gabarit corrigé (T3), un README, un déploiement par le moteur (T1).
**Tâches :**
- [x] Polices en chemin relatif (`styles.scss:3-11`) ; `tokenBases()` ; PKCE ; `redirectUri` par `loginRedirectUri` (origine et préfixe de l'app) — chantier failles, I2
- [x] Retirer `version: "3.9"`, obsolète, du compose
- [x] Ports liés à `${LAB_BIND_ADDR:-127.0.0.1}` (chantier failles, I1)
- [x] Coffre : `EncryptedTextField` chiffre sous `VAULT_ENCRYPTION_KEY`, relit l'ancienne clé dérivée de `SECRET_KEY` (`MultiFernet`) ; migration `0009_rechiffrer_coffre` ; valeur indéchiffrable = absente (chantier failles, F7/I3) — *coffre supprimé le 2026-12-12 (modal-ia, Lot 5) : la clé Mistral, seul secret qu'il gardait, a été purgée (migrations 0011, 0012) ; `api/fields.py` reste pour les anciennes migrations*
- [ ] `README.md` : contenu, IA du lab (Modal : chacun active l'IA de l'app pour son compte dans oauth-hub, et paie avec son crédit Modal), tests
**Tests à passer avant de clore le lot :**
- [x] WOFF2 en 200 derrière `/code-route/` ; `validate-app.sh code-route --quality-only` vert ; cloisonnement `ok` par le moteur — *2026-11-01 : WOFF2 vérifiés ; 2026-11-01 : cloisonnement `ok`, origine `moteur` (`<LAB_STATE_DIR>/tests/code-route.json`) ; 2026-11-08 : `--quality-only` code 0 (copie de ce dossier, outil `valq.sh` du chantier de nuit)*
- [x] `api/tests/test_coffre.py` (*retiré avec le coffre le 2026-12-12, modal-ia*) : ancienne clé relue puis rechiffrée, valeur en clair chiffrée, valeur corrompue absente et journalisée sans sa valeur, migration qui la laisse intacte
**Vérifié le :** 2026-11-01 — non déployé. `bash chantiers/tests/essai.sh code-route` : 93 tests OK (86 + 7 du coffre) ; image candidate `code-route-frontend:candidat` construite (polices en `./media/…`, `S256` dans le bundle) ; `docker compose config` : `host_ip: 127.0.0.1` sur les deux ports. Restent : README, WOFF2 en service, chemin à portes.
**Relecture du 2026-11-08 (nuit) :** « en cours » juste ; il ne reste que le `README.md` (absent du dépôt).

## Lot 5 — IA par Modal (chantier modal-ia)   ·   statut : livré
**Objectif :** plus aucune clé d'IA dans l'app : génération de questions et bilan passent par l'IA du lab
(client commun `api/lab_ai.py`, Modal par oauth-hub), payée par le compte Modal de la personne concernée.
**Tâches :**
- [x] `lab_ai.chat` (`api/mistral_client.py`) ; génération payée par l'administrateur qui lance (`GenerationIA.owner_sub`), bilan par l'élève (`QuizSession.utilisateur_sub`), tâches Celery par `on_behalf_of`
- [x] Coffre et clé Mistral purgés (`0011_purger_cle_mistral`, `0012_lab_ai`) ; route `/api/configuration-mistral/`, `seed_config_mistral`, paquet `mistralai` retirés
- [x] Assistant fiches (recherche web Mistral) retiré : `POST /api/assistant-fiches/message/` rend 410 `ai_feature_removed`
- [x] Erreurs uniformes `ai_<code>` (jamais 500) ; `backend/lab-ai.json` (`chat` → `qwen3-4b-instruct`) enregistré par `enregistrer_ia` au démarrage ; worker sur `sso-net`
**Tests à passer avant de clore le lot :**
- [x] Suite backend verte (`Ran 144 tests … OK`, dont 57 ciblés IA) ; `makemigrations --check` propre ; `ng build` OK
**Vérifié le :** 2026-12-12 — PR #6 (`e6d61ca`), déployée le 2026-12-12. Non éprouvé : un appel Modal réel.

## Lot 6 — IA lisible : état, phrase et lien justes (modal-ia v7)   ·   statut : en cours
**Objectif :** l'utilisateur sait avant d'agir si l'IA est prête, et pourquoi elle ne l'est pas
(en construction, en échec, à mettre à jour, crédit épuisé), avec un lien au texte juste.
**Tâches :**
- [x] `api/lab_ai.py`, `enregistrer_ia.py` et `frontend/src/app/shared/lab-ai/` recopiés du gabarit (I3 v7) ; test d'identité `api/tests/test_lab_ai_identite.py`
- [x] `GET /api/ai-status/` ; toute erreur d'IA par `LabAIError.as_dict()` (`manage_label`, `state`) ; l'état est gardé par les tâches (`GenerationIA.erreur_etat`, `AnalyseIA.contenu.erreur_ia`) ; une analyse d'avant v7 est rendue avec la phrase et le lien d'aujourd'hui
- [x] Bandeau `<app-ai-status-banner>` sur Génération IA, Mon bilan, Nouveau quiz, fin de quiz et Paramétrage ; `<app-ai-error>` pour les erreurs ; plus aucun libellé de lien écrit en dur
- [x] `lab-ai.json` : `"title": "Code de la route"` ; délais `LAB_AI_WAIT_S` / `LAB_AI_TIMEOUT_S` à 55 + 55 (sous le `timeout` de gunicorn) ; `VAULT_ENCRYPTION_KEY` facultative
- [ ] Déploiement (après celui d'oauth-hub, qui doit accepter `title`) et vérification en navigateur réel des bandeaux
**Tests à passer avant de clore le lot :**
- [x] Suite backend verte, avec 409 `building` et `budget` (`manage_label`, `state`) sur le lancement, `/api/ai-status/`, état gardé par les deux tâches ; `lab-ai.spec.ts` sous Node ; `ng build`
- [ ] En navigateur : bandeau affiché quand l'IA n'est pas activée, absent quand elle est prête
**Vérifié le :**

## Mise en service — chantier « failles » (2026-11-01)
Les mentions « non déployé » ci-dessus datent d'avant cette mise en service. Image construite pendant
que l'ancienne tournait, `scripts/app-test.sh` : 93 tests OK, puis `up -d --no-build` ; ports
publiés sur `127.0.0.1` ; client Keycloak passé en PKCE S256 exigé, URI de retour réduites à celles de
l'app (`create-app-client.sh --pkce --prune-uris`) ; cloisonnement `lab-runner` 3/3 avant et après le durcissement du client, puis de nouveau 3/3 sur Keycloak 26.8.1.
Restent les vérifications en navigateur réel notées dans les lots (images, coffres de clés, envois).
