"""Nettoyage des doublons de moments d'administration — étape 1 sur 2.

Cette migration REMPLIT la clé « jour » des fiches existantes et SUPPRIME les
enregistrements redondants, sans quoi les contraintes posées par 0028
refuseraient de s'appliquer.

Ce qui est supprimé sont des répétitions du même fait — le même moment marqué
« effectué » plusieurs fois, la même fiche DAR enregistrée plusieurs fois pour
un même moment — produites par le bug que ces deux migrations corrigent. Aucun
fait distinct n'est perdu, et le lien entre un suivi et sa fiche est REPORTÉ sur
la fiche conservée avant toute suppression (`observation_fiche` étant en
SET_NULL, supprimer sans reporter détacherait les suivis sans le moindre signal).

La marche arrière ne restaure pas les doublons : ils étaient l'anomalie.

⚠️ Les contraintes sont dans 0028 et non ici : PostgreSQL refuse un ALTER TABLE
sur une table modifiée dans la même transaction (« il reste des événements sur
les triggers »). Séparer les deux fait committer le nettoyage avant la pose.
"""
from django.db import migrations, models
from django.db.models import Count
from django.utils import timezone


def remplir_jour(apps, schema_editor):
    """Renseigne `jour` sur les fiches existantes, à partir de `date`.

    Même règle que `RapportSurveillanceInfirmiere.save()` : on convertit dans le
    fuseau courant avant de tronquer au jour, sinon une fiche de fin de soirée
    basculerait sur la veille.
    """
    Rapport = apps.get_model('CentreMedical', 'RapportSurveillanceInfirmiere')
    a_mettre = []
    for fiche in Rapport.objects.filter(jour__isnull=True).only('id', 'date'):
        if not fiche.date:
            continue
        fiche.jour = (timezone.localtime(fiche.date) if timezone.is_aware(fiche.date)
                      else fiche.date).date()
        a_mettre.append(fiche)
    if a_mettre:
        Rapport.objects.bulk_update(a_mettre, ['jour'])


def supprimer_doublons(apps, schema_editor):
    """Ne conserve qu'un seul enregistrement par fait métier.

    - un seul événement « effectué » par occurrence d'administration ;
    - une seule fiche d'observation par (prescription, jour, moment).
    Dans les deux cas on garde le PLUS RÉCENT : c'est celui que `statut_courant`
    et les écrans affichaient déjà.
    """
    Suivi = apps.get_model('CentreMedical', 'SuiviAdministration')
    Rapport = apps.get_model('CentreMedical', 'RapportSurveillanceInfirmiere')

    # 1) Événements « effectué » en double sur une même occurrence.
    groupes = (Suivi.objects.filter(statut='EFFECTUE')
               .values('administration_id')
               .annotate(n=Count('id'))
               .filter(n__gt=1))
    for groupe in groupes:
        evenements = list(Suivi.objects
                          .filter(administration_id=groupe['administration_id'], statut='EFFECTUE')
                          .order_by('-date_heure', '-id'))
        for vieux in evenements[1:]:
            vieux.delete()

    # 2) Fiches d'observation en double pour un même (prescription, jour, moment).
    triplets = (Rapport.objects.exclude(moment=None).exclude(jour=None)
                .values('prescription_id', 'jour', 'moment')
                .annotate(n=Count('id'))
                .filter(n__gt=1))
    for triplet in triplets:
        fiches = list(Rapport.objects
                      .filter(prescription_id=triplet['prescription_id'],
                              jour=triplet['jour'], moment=triplet['moment'])
                      .order_by('-date', '-id'))
        gardee = fiches[0]
        for vieille in fiches[1:]:
            # Indispensable : `observation_fiche` est en SET_NULL, donc supprimer
            # la fiche détacherait ses suivis sans le moindre signal.
            Suivi.objects.filter(observation_fiche=vieille).update(observation_fiche=gardee)
            vieille.delete()


def rien_a_faire(apps, schema_editor):
    """Marche arrière sans effet : les doublons supprimés étaient l'anomalie."""


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0026_patient_heure_type_traitement'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='administrationmedicament',
            name='uniq_admin_ligne_date_moment',
        ),
        migrations.AddField(
            model_name='rapportsurveillanceinfirmiere',
            name='jour',
            field=models.DateField(blank=True, null=True, verbose_name='Jour concerné'),
        ),
        # Nettoyage AVANT les contraintes : sur une base contenant déjà des
        # doublons, la pose échouerait.
        migrations.RunPython(remplir_jour, rien_a_faire),
        migrations.RunPython(supprimer_doublons, rien_a_faire),
        # `administrationmedicament` n'est pas modifiée par les RunPython
        # ci-dessus : sa contrainte peut être reposée dans cette transaction.
        migrations.AddConstraint(
            model_name='administrationmedicament',
            constraint=models.UniqueConstraint(fields=('ligne', 'date', 'moment'), name='uniq_admin_ligne_date_moment'),
        ),
    ]
