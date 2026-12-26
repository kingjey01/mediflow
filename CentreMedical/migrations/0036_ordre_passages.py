"""Ordre de lecture des passages — tâche 31, correctif.

Ne change AUCUNE colonne : uniquement l'ordre par défaut des passages.

`heure_arrivee` est nullable — les passages créés par le rattrapage de la 0034
n'en ont pas, `Patient.heure_arrivee` étant presque toujours vide. PostgreSQL
place les NULL EN DERNIER en tri croissant : le premier passage d'un patient
revenu le même jour se retrouvait donc APRÈS les suivants, et tout ce qui lit
« le dernier passage » (badge du dernier motif, en-tête d'épisode des écrans
médecin) désignait la consultation initiale au lieu de la vraie dernière venue.

Une heure absente veut dire « inconnue », donc antérieure aux heures connues du
même jour : `nulls_first=True`.
"""
from django.db import migrations
import django.db.models.expressions

from django.db import migrations
import django.db.models.expressions


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0035_prescription_passage'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='passage',
            options={'ordering': [django.db.models.expressions.OrderBy(django.db.models.expressions.F('date_arrivee')), django.db.models.expressions.OrderBy(django.db.models.expressions.F('heure_arrivee'), nulls_first=True), django.db.models.expressions.OrderBy(django.db.models.expressions.F('id'))], 'verbose_name': 'Passage patient', 'verbose_name_plural': 'Passages patient'},
        ),
    ]
