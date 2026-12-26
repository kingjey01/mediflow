# -*- coding: utf-8 -*-
"""Traçabilité du transfert décidé depuis une étape (tâche 53, §16 et §17).

La ligne ACTIVE d'un transfert ne disait ni sa nature (interne ou envoi vers un
hôpital), ni de quelle étape ni de quelle venue la décision était venue, ni si
elle avait clôturé l'épisode en ouvrant une consultation enfant. Quatre colonnes
NULLABLES lèvent ces ambiguïtés.

AUCUNE DONNÉE EXISTANTE N'EST PERDUE, et aucune n'est inventée :

  * les quatre colonnes sont nullables, donc les transferts antérieurs restent
    parfaitement valides — un transfert décidé à l'accueil n'a ni étape ni
    venue, et c'est la vérité ;

  * `type_mouvement` reçoit sa VRAIE valeur, reconstituée en deux temps :
      1. depuis `historique_Transfert`, quand la trace avant/après existe —
         c'est la source la plus fiable, elle a été écrite au moment de l'acte ;
      2. à défaut, depuis la SPÉCIALITÉ du destinataire : un `Medecin` de
         spécialité `HOPITAL` est un établissement extérieur (`models.py`, §16).
    Le `default='INTERNE'` du modèle n'est qu'un point de départ : sans ce
    RunPython, les transferts vers un hôpital seraient étiquetés « interne ».
"""
from django.db import migrations, models
import django.db.models.deletion


# Valeurs de TYPES_MOUVEMENT (models.py) : recopiées ici parce qu'une migration
# ne doit pas dépendre d'une constante du code, qui peut changer plus tard.
REORIENTATION, INTERNE, EXTERNE = 'REORIENTATION', 'INTERNE', 'EXTERNE'


def retablir_les_types(apps, schema_editor):
    Transfert = apps.get_model('CentreMedical', 'Transfert')
    Historique = apps.get_model('CentreMedical', 'historique_Transfert')

    a_corriger = []
    for t in Transfert.objects.exclude(medecin_id=None).select_related('medecin'):
        # 1) La trace de l'acte, quand elle existe et porte un type connu.
        trace = (Historique.objects
                 .filter(consult_id=t.consult_id, actuel_medecin_id=t.medecin_id)
                 .exclude(type_mouvement=None)
                 .order_by('-created_at', '-id')
                 .values_list('type_mouvement', flat=True)
                 .first())
        if trace:
            type_reel = trace
        # 2) Sinon, la nature du destinataire : un hôpital est un externe.
        elif (t.medecin.Specialite or '').strip().upper() == 'HOPITAL':
            type_reel = EXTERNE
        else:
            type_reel = INTERNE

        if t.type_mouvement != type_reel:
            t.type_mouvement = type_reel
            a_corriger.append(t)

    if a_corriger:
        Transfert.objects.bulk_update(a_corriger, ['type_mouvement'])


def rien(apps, schema_editor):
    """Retour arrière : les colonnes disparaissent, rien à défaire ici.

    On ne remet surtout pas `type_mouvement` à « INTERNE » : la colonne est
    supprimée par le `RemoveField` inverse, donc la valeur n'a plus de support.
    """


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0055_etape_soapt_suivi_clinique'),
    ]

    operations = [
        migrations.AddField(
            model_name='transfert',
            name='type_mouvement',
            field=models.CharField(
                choices=[('REORIENTATION', 'Réorientation'), ('INTERNE', 'Transfert interne'),
                         ('EXTERNE', 'Transfert externe')],
                default='INTERNE', max_length=15, verbose_name='Type de mouvement'),
        ),
        migrations.AddField(
            model_name='transfert',
            name='etape',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name='transferts', to='CentreMedical.consultationetape',
                verbose_name='Étape de consultation'),
        ),
        migrations.AddField(
            model_name='transfert',
            name='passage',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name='transferts', to='CentreMedical.passage',
                verbose_name='Passage (venue)'),
        ),
        migrations.AddField(
            model_name='transfert',
            name='consult_cible',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name='transferts_entrants', to='CentreMedical.consultation',
                verbose_name='Consultation ouverte (clôture)'),
        ),
        # L'index suit `historique_Transfert`, qui indexe déjà
        # (sirccussal, type_mouvement) : les deux tables répondent aux mêmes
        # questions, elles se parcourent donc avec les mêmes clés.
        #
        # Le NOM est celui que Django génère pour cet index — recopié à
        # l'identique, et c'est indispensable : un autre nom ferait apparaître
        # une migration fantôme au prochain `makemigrations`.
        migrations.AddIndex(
            model_name='transfert',
            index=models.Index(fields=['sirccussal', 'type_mouvement'],
                               name='CentreMedic_sirccus_77728b_idx'),
        ),
        migrations.RunPython(retablir_les_types, rien),
    ]
