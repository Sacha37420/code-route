"""Corrige une question d'amorçage (0005) dont la réponse attendue était fausse :
un panneau de danger est implanté à environ 150 m du risque HORS agglomération,
à environ 50 m EN agglomération. L'énoncé disait « en agglomération » et
attendait « Vrai » — contredit d'ailleurs par sa propre explication générale.

On corrige l'énoncé (la bonne réponse reste « Vrai ») et l'explication de
« Faux ». Une question déjà retouchée par un administrateur (énoncé différent)
n'est pas touchée.
"""
from django.db import migrations

ANCIEN_ENONCE = (
    "Un panneau de danger (triangle à fond blanc, liseré rouge) annonce un risque "
    "situé à environ 150 m en agglomération."
)
NOUVEL_ENONCE = (
    "Un panneau de danger (triangle à fond blanc, liseré rouge) annonce un risque "
    "situé à environ 150 m hors agglomération."
)
ANCIENNE_EXPLICATION_FAUX = "C'est bien la distance d'annonce habituelle en agglomération."
NOUVELLE_EXPLICATION_FAUX = (
    "C'est bien la distance d'annonce habituelle hors agglomération "
    "(environ 50 m en agglomération)."
)


def _remplacer(apps, enonce_avant, enonce_apres, explication_avant, explication_apres):
    Question = apps.get_model('api', 'Question')
    Reponse = apps.get_model('api', 'Reponse')
    for question in Question.objects.filter(enonce=enonce_avant, type='vrai_faux'):
        question.enonce = enonce_apres
        question.save(update_fields=['enonce'])
        Reponse.objects.filter(question=question, texte='Faux', explication=explication_avant).update(
            explication=explication_apres,
        )


def corriger(apps, schema_editor):
    _remplacer(apps, ANCIEN_ENONCE, NOUVEL_ENONCE, ANCIENNE_EXPLICATION_FAUX, NOUVELLE_EXPLICATION_FAUX)


def revenir(apps, schema_editor):
    # Rend à 0005 l'énoncé qu'elle sait retirer (unload_data, par énoncé).
    _remplacer(apps, NOUVEL_ENONCE, ANCIEN_ENONCE, NOUVELLE_EXPLICATION_FAUX, ANCIENNE_EXPLICATION_FAUX)


class Migration(migrations.Migration):

    dependencies = [
        ('api', '0009_rechiffrer_coffre'),
    ]

    operations = [
        migrations.RunPython(corriger, revenir),
    ]
