"""Examens paracliniques — étape 3 de la tâche 31.

Trace l'ACTE DE VALIDATION d'un examen, celui qui fait passer son statut à
REALISE depuis l'écran du laboratoire.

Le modèle `ExamEffectuez` porte déjà un `user`, mais c'est le MÉDECIN
prescripteur : sans ces deux champs, rien n'indiquait qui avait validé ni quand.
C'est la seule raison d'être de cette migration — les statuts eux-mêmes
(DEMANDE / EN_COURS / REALISE) existent depuis la 0031 et ne changent pas.

Les deux colonnes sont nullables : aucune ligne existante n'est touchée, aucune
donnée n'est supprimée. Les examens déjà REALISE par le rattrapage de la 0031
restent simplement sans valideur, ce qui est exact — ils l'ont été par migration,
pas par un utilisateur.
"""
from django.db import migrations, models
import django.db.models.deletion

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('parametrage', '0002_alter_customuser_affectation_alter_customuser_groups_and_more'),
        ('CentreMedical', '0031_examens_paracliniques'),
    ]

    operations = [
        migrations.AddField(
            model_name='exameffectuez',
            name='date_validation',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Date de validation'),
        ),
        migrations.AddField(
            model_name='exameffectuez',
            name='valide_par',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='parametrage.customuser', verbose_name='Validé par'),
        ),
    ]
