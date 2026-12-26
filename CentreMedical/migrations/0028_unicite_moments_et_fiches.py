"""Un moment d'administration ne peut être enregistré qu'une seule fois — étape 2 sur 2.

Pose les deux contraintes qui manquaient, une fois le nettoyage de 0027 committé
(voir l'en-tête de 0027 : PostgreSQL refuse un ALTER TABLE sur une table modifiée
dans la même transaction).

- `uniq_fiche_presc_jour_moment` : une seule fiche d'observation par
  (prescription, jour, moment). `moment` étant nullable, les fiches DAR
  « classiques » (sans moment) ne sont pas concernées — c'est voulu.
- `uniq_suivi_effectue_par_administration` : au plus UN événement « effectué »
  par occurrence d'administration. Index PARTIEL : les « non effectué » restent
  libres, la relève doit pouvoir reprendre un soin déclaré non fait.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0027_nettoyage_doublons_moments'),
    ]

    operations = [
        migrations.AddConstraint(
            model_name='rapportsurveillanceinfirmiere',
            constraint=models.UniqueConstraint(fields=('prescription', 'jour', 'moment'), name='uniq_fiche_presc_jour_moment'),
        ),
        migrations.AddConstraint(
            model_name='suiviadministration',
            constraint=models.UniqueConstraint(condition=models.Q(('statut', 'EFFECTUE')), fields=('administration',), name='uniq_suivi_effectue_par_administration'),
        ),
    ]
