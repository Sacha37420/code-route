from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('api', '0012_lab_ai'),
    ]

    operations = [
        migrations.AddField(
            model_name='generationia',
            name='erreur_etat',
            field=models.CharField(blank=True, default='', max_length=20),
        ),
    ]
