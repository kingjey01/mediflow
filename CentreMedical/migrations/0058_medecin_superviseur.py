# Tâche 65 — supervision médecin (lecture seule).
#
# AJOUT DE COLONNE SEUL. `default=False` : aucune fiche existante ne devient
# superviseur, et aucune donnée n'est réécrite. Le droit s'accorde ensuite
# fiche par fiche, depuis l'admin « Médecin ».

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0057_medecin_numero_ordre'),
    ]

    operations = [
        migrations.AddField(
            model_name='medecin',
            name='superviseur',
            field=models.BooleanField(
                default=False, verbose_name='Superviseur',
                help_text='Consulte les données médicales de tous les médecins '
                          'de sa succursale, en lecture seule.'),
        ),
    ]
