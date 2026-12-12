from django.urls import path, include
from rest_framework.routers import DefaultRouter

from . import lab_ai
from .views import (
    MeView, ThemeViewSet, FicheCoursViewSet, SiteExterneViewSet,
    IllustrationsDisponiblesView, QuestionViewSet,
    QuizDemarrerView, QuizRepondreView, QuizTerminerView,
    QuizHistoriqueView, QuizSessionDetailView,
    MonBilanView,
    GenerationIALancerView, GenerationIAListView, GenerationIAStatutView,
    AssistantFichesView,
)

router = DefaultRouter()
router.register('themes', ThemeViewSet, basename='theme')
router.register('fiches', FicheCoursViewSet, basename='fiche')
router.register('sites-externes', SiteExterneViewSet, basename='site-externe')
router.register('questions', QuestionViewSet, basename='question')

urlpatterns = [
    path('me/', MeView.as_view()),
    # État de l'IA du lab pour l'utilisateur connecté (contrat modal-ia I3 v7).
    path('ai-status/', lab_ai.status_view),
    path('illustrations-disponibles/', IllustrationsDisponiblesView.as_view()),

    path('quiz/demarrer/', QuizDemarrerView.as_view()),
    path('quiz/historique/', QuizHistoriqueView.as_view()),
    path('quiz/<int:session_id>/', QuizSessionDetailView.as_view()),
    path('quiz/<int:session_id>/repondre/', QuizRepondreView.as_view()),
    path('quiz/<int:session_id>/terminer/', QuizTerminerView.as_view()),

    path('mon-bilan/', MonBilanView.as_view()),

    path('generation-ia/', GenerationIAListView.as_view()),
    path('generation-ia/lancer/', GenerationIALancerView.as_view()),
    path('generation-ia/<int:generation_id>/statut/', GenerationIAStatutView.as_view()),

    path('assistant-fiches/message/', AssistantFichesView.as_view()),

    path('', include(router.urls)),
]
