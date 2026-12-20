from celery import shared_task
from django.db import transaction

# Nombre de questions ratées récentes transmises en contexte à l'IA —
# borne la taille du prompt, les plus récentes étant les plus pertinentes
# pour un plan de révision actuel.
NB_QUESTIONS_RATEES_CONTEXTE = 15

# Trace dans `GenerationIA.modele` : le modèle exact est choisi par oauth-hub
# (catalogue, `lab-ai.json`), l'app n'en connaît que le service.
MODELE_IA = 'IA du lab (chat)'


@shared_task
def analyser_resultats(utilisateur_email: str, session_id: int | None = None) -> None:
    """Déclenchée en fin de quiz (QuizTerminerView) — agrège l'historique complet
    de l'usager par thème et demande à l'IA du lab un diagnostic structuré
    (points forts/faibles, plan de révision, résumé encourageant).

    Qui paie (chantier « modal-ia », D1) : l'élève dont ce sont les résultats. La
    tâche n'a pas de jeton : elle appelle avec `on_behalf_of` = le `sub` mémorisé
    sur la session terminée (`QuizSession.utilisateur_sub`) — seul l'identifiant de
    session passe par le courtier, jamais un jeton. Sans `sub` connu (session
    antérieure, tâche mise en file avant le déploiement), aucun appel : repli.

    Best-effort vis-à-vis de l'IA : si elle n'est pas activée ou si l'appel échoue,
    une AnalyseIA est quand même enregistrée avec les seules statistiques, un
    résumé de repli et le code `ai_<code>` (`contenu.erreur_ia`) — 'Mon bilan'
    affiche toujours quelque chose de cohérent, jamais une page cassée.
    """
    from . import lab_ai, mistral_client, prompts_mistral
    from .models import AnalyseIA, QuizReponse, QuizSession, Reponse

    sub = ''
    if session_id is not None:
        sub = (
            QuizSession.objects
            .filter(pk=session_id, utilisateur_email__iexact=utilisateur_email)
            .values_list('utilisateur_sub', flat=True)
            .first()
        ) or ''

    # Sessions terminées seulement (lot 3, décision du propriétaire du 2026-12-20) : un quiz
    # abandonné ne compte pas dans le bilan — ses questions sans réponse n'y sont pas des échecs.
    reponses = (
        QuizReponse.objects
        .filter(session__utilisateur_email__iexact=utilisateur_email, session__date_fin__isnull=False)
        .select_related('question__theme')
    )
    if not reponses.exists():
        return

    par_theme: dict[str, dict[str, int]] = {}
    for r in reponses:
        theme_nom = r.question.theme.nom
        stats = par_theme.setdefault(theme_nom, {'total': 0, 'correctes': 0})
        stats['total'] += 1
        if r.correcte:
            stats['correctes'] += 1

    stats_par_theme = {
        theme: {
            'total': s['total'],
            'correctes': s['correctes'],
            'taux_reussite': round(100 * s['correctes'] / s['total']),
        }
        for theme, s in par_theme.items()
    }

    ratees = list(
        reponses.filter(correcte=False).order_by('-id')[:NB_QUESTIONS_RATEES_CONTEXTE]
    )
    questions_ratees = []
    for qr in ratees:
        pieges = list(
            Reponse.objects
            .filter(id__in=qr.reponses_choisies, correcte=False)
            .exclude(explication='')
            .values_list('explication', flat=True)
        )
        questions_ratees.append({
            'theme': qr.question.theme.nom,
            'enonce': qr.question.enonce,
            'explication_generale': qr.question.explication_generale,
            'pieges': pieges,
        })

    contenu = {'stats_par_theme': stats_par_theme}
    resume_texte = ''

    try:
        if not sub:
            raise lab_ai.LabAIError('not_ready')
        system, message, schema = prompts_mistral.construire_prompt_analyse(stats_par_theme, questions_ratees)
        diagnostic = mistral_client.completer_json(system, message, schema, on_behalf_of=sub)
        contenu['diagnostic'] = diagnostic
        resume_texte = diagnostic.get('resume', '') if isinstance(diagnostic.get('resume'), str) else ''
    except lab_ai.LabAIError as exc:
        # Corps complet (phrase, lien, texte du lien, état) : 'Mon bilan' l'affiche tel quel.
        contenu['erreur_ia'] = exc.as_dict()
        if exc.code in ('not_ready', 'budget'):
            resume_texte = (
                "Voici vos statistiques de progression — activez l'IA de cette application "
                "pour obtenir un plan de révision personnalisé."
            )
        else:
            resume_texte = (
                "Vos statistiques de progression sont à jour ci-dessous — l'analyse IA "
                "détaillée n'a pas pu être générée cette fois, réessayez après un prochain quiz."
            )

    AnalyseIA.objects.create(
        utilisateur_email=utilisateur_email,
        contenu=contenu,
        resume_texte=resume_texte,
    )


# Taille de l'échantillon few-shot fourni à l'IA — quelques exemples
# suffisent (cf. to_do_code_route.md Lot 4), pas besoin de tout le thème.
TAILLE_ECHANTILLON_GENERATION = 8


@shared_task
def generer_questions(generation_id: int) -> None:
    """Déclenchée manuellement (page admin « Génération IA »). Fournit à l'IA du lab
    un échantillon de questions déjà validées du thème/difficulté demandés et
    insère les questions produites avec origine='ia', statut='proposee' —
    jamais validées automatiquement (cf. CLAUDE.md, aucune question IA n'est
    jamais servie dans un quiz réel sans validation humaine explicite).

    Qui paie (chantier « modal-ia », D1) : l'administrateur qui a lancé la
    génération — `on_behalf_of` = `GenerationIA.owner_sub`, mémorisé au lancement.
    Un échec de l'IA clôt la génération en erreur avec `erreur_code = ai_<code>`."""
    from . import lab_ai, mistral_client, prompts_mistral
    from .models import GenerationIA, Question, Reponse
    from .serializers import TYPES_REPONSE_UNIQUE

    generation = GenerationIA.objects.select_related('theme').get(pk=generation_id)

    echantillon_qs = (
        Question.objects
        .filter(theme=generation.theme, difficulte=generation.difficulte, statut='validee')
        .prefetch_related('reponses')
        .order_by('?')[:TAILLE_ECHANTILLON_GENERATION]
    )
    echantillon = [
        {
            'enonce': q.enonce,
            'type': q.type,
            'explication_generale': q.explication_generale,
            'reponses': [
                {'texte': r.texte, 'correcte': r.correcte, 'explication': r.explication}
                for r in q.reponses.all()
            ],
        }
        for q in echantillon_qs
    ]

    if not echantillon:
        generation.statut = 'erreur'
        generation.erreur_message = (
            "Aucune question déjà validée pour ce thème et cette difficulté — "
            "un premier amorçage manuel est requis avant de pouvoir générer (cf. Lot 4)."
        )
        generation.save(update_fields=['statut', 'erreur_message'])
        return

    system, message, schema = prompts_mistral.construire_prompt_generation(
        generation.theme.nom, generation.difficulte, generation.nombre_demande, echantillon,
    )
    generation.prompt_utilise = message

    try:
        if not generation.owner_sub:
            # Génération lancée avant le chantier « modal-ia » : personne à faire payer.
            raise lab_ai.LabAIError('not_ready')
        resultat = mistral_client.completer_json(
            system, message, schema, on_behalf_of=generation.owner_sub,
        )
    except lab_ai.LabAIError as exc:
        generation.statut = 'erreur'
        generation.erreur_code = f'ai_{exc.code}'
        generation.erreur_etat = exc.state or ''
        generation.erreur_message = exc.detail
        generation.save(update_fields=['statut', 'erreur_code', 'erreur_etat', 'erreur_message',
                                       'prompt_utilise'])
        return

    # Le schéma n'est contrôlé qu'au premier niveau : une réponse valide mais
    # inattendue (liste à la place d'un objet, question en texte
    # libre…) doit clore la génération en erreur, pas la laisser « en_cours »
    # pour toujours. La transaction écarte les questions déjà insérées du lot.
    nombre_genere = 0
    try:
        with transaction.atomic():
            for q_data in resultat.get('questions', []):
                reponses_data = q_data.get('reponses', [])
                # Une question sans réponse correcte identifiée est inexploitable dans
                # un quiz — on l'écarte plutôt que de la proposer cassée à la validation.
                if not any(r.get('correcte') for r in reponses_data):
                    continue
                # Réponse unique (boutons radio) mais plusieurs bonnes réponses :
                # impossible à réussir, même règle que la saisie manuelle.
                type_question = q_data.get('type', 'qcm_unique')
                if (type_question in TYPES_REPONSE_UNIQUE
                        and sum(1 for r in reponses_data if r.get('correcte')) > 1):
                    continue
                question = Question.objects.create(
                    theme=generation.theme,
                    enonce=q_data.get('enonce', ''),
                    type=type_question,
                    difficulte=generation.difficulte,
                    explication_generale=q_data.get('explication_generale', ''),
                    origine='ia',
                    statut='proposee',
                    generation=generation,
                )
                for r_data in reponses_data:
                    Reponse.objects.create(
                        question=question,
                        texte=r_data.get('texte', ''),
                        correcte=bool(r_data.get('correcte')),
                        explication=r_data.get('explication') or '',
                    )
                nombre_genere += 1
    except Exception as exc:                        # noqa: BLE001 — forme libre venue du modèle
        generation.statut = 'erreur'
        generation.erreur_code = 'ai_bad_response'
        generation.erreur_message = f"Réponse de l'IA de forme inattendue : {type(exc).__name__}."
        generation.save(update_fields=['statut', 'erreur_code', 'erreur_message', 'prompt_utilise'])
        return

    generation.nombre_genere = nombre_genere
    generation.statut = 'terminee' if nombre_genere > 0 else 'erreur'
    if nombre_genere == 0:
        generation.erreur_message = "L'IA n'a produit aucune question exploitable pour cette demande."
    generation.modele = MODELE_IA
    generation.save(update_fields=['nombre_genere', 'statut', 'erreur_message', 'prompt_utilise', 'modele'])
