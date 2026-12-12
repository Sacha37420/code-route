"""Efface la clé Mistral du lab (chantier « modal-ia », D6).

L'IA de code-route passe désormais par l'IA du lab (Modal, par oauth-hub) : plus
aucune clé de fournisseur n'est gardée ici. La ligne de `configuration_mistral`
est supprimée AVANT que la migration 0012 ne retire la table, pour qu'aucune clé
ne survive dans une sauvegarde prise entre les deux. Le titulaire est prévenu à
part pour révoquer la clé chez Mistral.

Sans retour arrière possible : une clé effacée ne se reconstitue pas (le retour
arrière ne fait rien, la table recréée par 0012 reste vide).
"""
from django.db import migrations


def purger(apps, schema_editor):
    # Suppression directe (aucun signal) : la valeur chiffrée n'est jamais lue ni
    # déchiffrée.
    apps.get_model('api', 'ConfigurationMistral')._base_manager.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ('api', '0010_corriger_question_panneau_danger'),
    ]

    operations = [
        migrations.RunPython(purger, migrations.RunPython.noop),
    ]
