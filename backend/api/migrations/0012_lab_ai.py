"""Passage à l'IA du lab (chantier « modal-ia », I4) — schéma.

- `ConfigurationMistral` (table `configuration_mistral`, clé Mistral du lab) :
  retirée, après avoir été vidée par 0011.
- `QuizSession.utilisateur_sub` : `sub` Keycloak de l'élève, mémorisé au début
  (ou à la fin) du quiz ; l'analyse de fin de quiz (Celery) paie en son nom.
- `GenerationIA.owner_sub` : `sub` de l'administrateur qui lance une génération ;
  la tâche Celery paie en son nom.
- `GenerationIA.erreur_code` : `ai_<code>` quand l'IA du lab a fait échouer la
  génération.
- `GenerationIA.deepsearch` : gardé pour l'historique (recherche web retirée, D5).
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('api', '0011_purger_cle_mistral'),
    ]

    operations = [
        migrations.DeleteModel(name='ConfigurationMistral'),
        migrations.AlterField(
            model_name='generationia',
            name='deepsearch',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='generationia',
            name='owner_sub',
            field=models.CharField(blank=True, default='', max_length=255),
        ),
        migrations.AddField(
            model_name='generationia',
            name='erreur_code',
            field=models.CharField(blank=True, default='', max_length=40),
        ),
        migrations.AddField(
            model_name='quizsession',
            name='utilisateur_sub',
            field=models.CharField(blank=True, default='', max_length=255),
        ),
    ]
