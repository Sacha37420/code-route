from rest_framework import serializers

from . import lab_ai
from .models import (
    Theme, FicheCours, SiteExterne, Question, Reponse, QuizSession, QuizReponse,
    AnalyseIA, GenerationIA,
)


def valider_chemin_illustration(value: str) -> str:
    """`illustration_path` est écrivable directement (banque Wikimedia) et part
    tel quel dans l'URL de storage (`…/content/<chemin>`) : un chemin relatif
    simple seulement — ni `/` en tête, ni segment vide, `.` ou `..`, ni `\\`,
    `?`, `#`, `%` ou caractère de contrôle, qui viseraient une autre route ou un
    autre espace de storage."""
    if not value:
        return value
    if (value.startswith('/') or any(s in ('', '.', '..') for s in value.split('/'))
            or any(c in value for c in '\\?#%') or any(ord(c) < 32 or ord(c) == 127 for c in value)):
        raise serializers.ValidationError("Chemin d'illustration invalide.")
    return value


class ThemeSerializer(serializers.ModelSerializer):
    class Meta:
        model = Theme
        fields = ['id', 'nom', 'description', 'ordre']


class FicheCoursSerializer(serializers.ModelSerializer):
    illustration_file = serializers.FileField(write_only=True, required=False, allow_null=True)
    theme_nom = serializers.CharField(source='theme.nom', read_only=True)

    class Meta:
        model = FicheCours
        fields = [
            'id', 'theme', 'theme_nom', 'titre', 'contenu', 'ordre',
            'illustration_path', 'illustration_credit', 'illustration_file',
        ]
        # illustration_path est normalement dérivé de illustration_file (upload) mais
        # reste écrivable directement pour réutiliser une image déjà en storage —
        # cf. le sélecteur alimenté par GET /api/illustrations-disponibles/
        # (banque Wikimedia amorcée par seed_illustrations_wikimedia).

    def validate_illustration_path(self, value):
        # Valeur inchangée (le formulaire la renvoie) : pas recontrôlée.
        if value == getattr(self.instance, 'illustration_path', None):
            return value
        return valider_chemin_illustration(value)


class SiteExterneSerializer(serializers.ModelSerializer):
    class Meta:
        model = SiteExterne
        fields = ['id', 'nom', 'url', 'statut', 'offre_resume', 'date_verification', 'ordre']


# ── Banque de questions (admin) ─────────────────────────────────────────────

# Types de question où l'usager ne coche qu'une case (boutons radio du quiz).
TYPES_REPONSE_UNIQUE = ('qcm_unique', 'vrai_faux')


class ReponseAdminSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)

    class Meta:
        model = Reponse
        fields = ['id', 'texte', 'correcte', 'explication']


class QuestionAdminSerializer(serializers.ModelSerializer):
    """Vue complète (réponses + statut) — réservée aux admins, cf. IsAdmin sur
    QuestionViewSet. Un usager ne doit jamais parcourir la banque brute avec
    les bonnes réponses visibles en dehors d'un quiz (cf. QuestionQuizSerializer)."""

    reponses = ReponseAdminSerializer(many=True)
    illustration_file = serializers.FileField(write_only=True, required=False, allow_null=True)
    theme_nom = serializers.CharField(source='theme.nom', read_only=True)

    class Meta:
        model = Question
        fields = [
            'id', 'theme', 'theme_nom', 'enonce', 'type', 'difficulte',
            'illustration_path', 'illustration_credit', 'illustration_file',
            'explication_generale', 'origine', 'statut', 'generation', 'cree_le',
            'reponses',
        ]
        read_only_fields = ['origine', 'generation', 'cree_le']

    def validate_illustration_path(self, value):
        # Valeur inchangée (le formulaire la renvoie) : pas recontrôlée.
        if value == getattr(self.instance, 'illustration_path', None):
            return value
        return valider_chemin_illustration(value)

    def validate_reponses(self, value):
        # Sans bonne réponse, une question est inexploitable dans un quiz : rien
        # de ce qu'on coche n'est juste (même règle que pour les questions
        # générées, cf. tasks.generer_questions).
        if not any(r.get('correcte') for r in value):
            raise serializers.ValidationError('Au moins une réponse doit être marquée correcte.')
        return value

    def validate(self, attrs):
        # QCM à réponse unique et vrai/faux : le quiz propose des boutons radio,
        # une seule case cochable — avec deux bonnes réponses, la question ne
        # peut jamais être réussie. Type et réponses lus sur l'instance quand
        # une modification partielle ne les renvoie pas.
        type_question = attrs.get('type', getattr(self.instance, 'type', None))
        if 'reponses' in attrs:
            nb_bonnes = sum(1 for r in attrs['reponses'] if r.get('correcte'))
        elif self.instance is not None:
            nb_bonnes = self.instance.reponses.filter(correcte=True).count()
        else:
            nb_bonnes = 0
        if type_question in TYPES_REPONSE_UNIQUE and nb_bonnes > 1:
            raise serializers.ValidationError({'reponses': [
                'Une question à réponse unique (QCM unique ou vrai/faux) a une seule bonne réponse.',
            ]})
        return attrs

    def create(self, validated_data):
        reponses_data = validated_data.pop('reponses')
        question = Question.objects.create(**validated_data)
        for reponse_data in reponses_data:
            reponse_data.pop('id', None)
            Reponse.objects.create(question=question, **reponse_data)
        return question

    def update(self, instance, validated_data):
        reponses_data = validated_data.pop('reponses', None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        if reponses_data is not None:
            gardees = set()
            for reponse_data in reponses_data:
                rid = reponse_data.pop('id', None)
                if rid and instance.reponses.filter(id=rid).exists():
                    Reponse.objects.filter(id=rid).update(**reponse_data)
                    gardees.add(rid)
                else:
                    nouvelle = Reponse.objects.create(question=instance, **reponse_data)
                    gardees.add(nouvelle.id)
            instance.reponses.exclude(id__in=gardees).delete()
        return instance


# ── Moteur de quiz (usager) ─────────────────────────────────────────────────

class ReponseQuizSerializer(serializers.ModelSerializer):
    """Sans `correcte` ni `explication` — envoyée pendant le quiz, avant
    correction, pour ne jamais exposer la bonne réponse au client."""

    class Meta:
        model = Reponse
        fields = ['id', 'texte']


class QuestionQuizSerializer(serializers.ModelSerializer):
    reponses = ReponseQuizSerializer(many=True)
    theme_nom = serializers.CharField(source='theme.nom', read_only=True)

    class Meta:
        model = Question
        fields = [
            'id', 'theme', 'theme_nom', 'enonce', 'type', 'difficulte',
            'illustration_path', 'illustration_credit', 'reponses',
        ]


class QuestionReviewSerializer(serializers.ModelSerializer):
    """Vue complète d'une question une fois répondue — historique/correction."""

    reponses = ReponseAdminSerializer(many=True)
    theme_nom = serializers.CharField(source='theme.nom', read_only=True)

    class Meta:
        model = Question
        fields = [
            'id', 'theme', 'theme_nom', 'enonce', 'type', 'difficulte',
            'illustration_path', 'illustration_credit', 'explication_generale', 'reponses',
        ]


def deja_repondue(quiz_reponse) -> bool:
    """La question a-t-elle déjà reçu une réponse dans cette session ?

    Pas de champ dédié en base : la ligne pré-créée au démarrage du quiz n'a ni
    choix ni temps, et QuizRepondreView enregistre toujours un temps (0 si le
    client n'en envoie pas) — une réponse vide est donc reconnue elle aussi."""
    return bool(quiz_reponse.reponses_choisies) or quiz_reponse.temps_ms is not None


class QuizReponseDetailSerializer(serializers.ModelSerializer):
    question = serializers.SerializerMethodField()

    class Meta:
        model = QuizReponse
        fields = ['id', 'question', 'reponses_choisies', 'correcte', 'temps_ms']

    def get_question(self, obj):
        # La correction n'est rendue qu'une fois la session terminée ou la
        # question répondue : sinon ce détail livrait toutes les bonnes réponses
        # d'un quiz en cours (cf. deja_repondue).
        revelee = obj.session.date_fin is not None or deja_repondue(obj)
        serializer = QuestionReviewSerializer if revelee else QuestionQuizSerializer
        return serializer(obj.question).data


class QuizSessionSerializer(serializers.ModelSerializer):
    class Meta:
        model = QuizSession
        fields = [
            'id', 'date_debut', 'date_fin', 'themes_filtres',
            'difficulte_filtree', 'nombre_questions', 'score',
        ]


class QuizSessionDetailSerializer(serializers.ModelSerializer):
    reponses_donnees = QuizReponseDetailSerializer(many=True, read_only=True)

    class Meta:
        model = QuizSession
        fields = [
            'id', 'date_debut', 'date_fin', 'themes_filtres',
            'difficulte_filtree', 'nombre_questions', 'score', 'reponses_donnees',
        ]


# ── Bilan IA (Lot 3) ─────────────────────────────────────────────────────────

class AnalyseIASerializer(serializers.ModelSerializer):
    class Meta:
        model = AnalyseIA
        fields = ['id', 'date', 'contenu', 'resume_texte']

    def to_representation(self, instance):
        data = super().to_representation(instance)
        contenu = data.get('contenu')
        erreur = contenu.get('erreur_ia') if isinstance(contenu, dict) else None
        if isinstance(erreur, dict):
            # Phrase, lien et texte du lien toujours rendus par le client commun (I3 v7),
            # d'après le code et l'état enregistrés : une analyse enregistrée avant la v7
            # (sans `manage_label`, budget vers « Mes IA ») s'affiche comme une neuve.
            code = erreur.get('code')
            try:
                if not (isinstance(code, str) and code.startswith('ai_')):
                    raise KeyError(code)
                state = erreur.get('state')
                refait = lab_ai.LabAIError(code.removeprefix('ai_'),
                                           state if isinstance(state, str) else None).as_dict()
            except KeyError:
                refait = None
            data['contenu'] = {**contenu, 'erreur_ia': refait}
        return data


# ── Génération IA de questions (Lot 4) ──────────────────────────────────────

class GenerationIASerializer(serializers.ModelSerializer):
    theme_nom = serializers.CharField(source='theme.nom', read_only=True)
    # Corps `ai_*` de l'échec (`LabAIError(code, état).as_dict()` : phrase, lien, texte du
    # lien, état — contrat modal-ia I3 v7), reconstruit depuis `erreur_code`/`erreur_etat` ;
    # `null` si la génération n'a pas échoué à cause de l'IA. `manage_url` reste pour les
    # anciens clients.
    erreur_ia = serializers.SerializerMethodField()
    manage_url = serializers.SerializerMethodField()

    class Meta:
        model = GenerationIA
        fields = [
            'id', 'theme', 'theme_nom', 'difficulte', 'date', 'modele',
            'nombre_demande', 'nombre_genere', 'statut', 'erreur_message', 'erreur_code',
            'erreur_ia', 'manage_url', 'deepsearch',
        ]
        read_only_fields = ['date', 'modele', 'nombre_genere', 'statut', 'erreur_message',
                            'erreur_code', 'deepsearch']

    def get_erreur_ia(self, obj) -> dict | None:
        code = obj.erreur_code or ''
        if not code.startswith('ai_') or len(code) == 3:
            return None
        try:
            return lab_ai.LabAIError(code.removeprefix('ai_'), obj.erreur_etat or None).as_dict()
        except KeyError:   # code inconnu du client commun (donnée ancienne ou corrompue)
            return None

    def get_manage_url(self, obj) -> str | None:
        return (self.get_erreur_ia(obj) or {}).get('manage_url')


class GenerationIADetailSerializer(GenerationIASerializer):
    """Ajoute les questions produites par cette génération — pour la vue de
    résultat (polling), sans avoir à refaire un GET /api/questions/?generation=."""

    questions = QuestionAdminSerializer(many=True, read_only=True)

    class Meta(GenerationIASerializer.Meta):
        fields = GenerationIASerializer.Meta.fields + ['questions']
