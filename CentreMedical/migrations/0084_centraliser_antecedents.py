# TÂCHE 1426 — centralisation des antécédents HISTORIQUES dans le dossier patient.
#
# Les sélections passées vivent dans `ConsultationEtapeValeur` (une ligne par
# case cochée, rattachée à une EXÉCUTION d'étape). Le nouveau modèle
# `AntecedentPatient` ajoute la couche longitudinale, mais sans reprise les
# antécédents déjà saisis resteraient invisibles dans le dossier unique.
#
# UNE LIGNE PAR (PATIENT, LIBELLÉ), datée de la PREMIÈRE consultation où
# l'antécédent a été coché. On ne crée pas une ligne par suivi : l'ancien écran
# pré-cochait les antécédents de la venue précédente, si bien qu'un même
# antécédent apparaît dans plusieurs exécutions sans qu'il s'agisse d'une
# récidive. Créer une ligne par exécution fabriquerait de fausses occurrences.
# L'information d'origine n'est ni modifiée ni supprimée : elle reste dans les
# exécutions d'étapes, et la migration ne fait que la RENDRE LISIBLE.
from django.db import migrations

MARQUEUR = ("Repris de l'historique des consultations antérieures "
            "(migration 1426). La date affichée est celle de la PREMIÈRE "
            "saisie connue, et non nécessairement celle de l'événement : "
            "l'ancien écran ne la demandait pas. Corrigez-la si elle est "
            "connue.")


def centraliser(apps, schema_editor):
    Valeur = apps.get_model('CentreMedical', 'ConsultationEtapeValeur')
    Antecedent = apps.get_model('CentreMedical', 'AntecedentPatient')

    lignes = (Valeur.objects
              .filter(champ__code='antecedents',
                      option__isnull=False,
                      consultation_etape__consultation__patient__isnull=False)
              .values(
                  'option_id', 'option__libelle',
                  'champ_id', 'champ__libelle',
                  'consultation_etape__consultation_id',
                  'consultation_etape__consultation__patient_id',
                  'consultation_etape__consultation__patient__sirccussal_id',
                  'consultation_etape__passage_id',
                  'consultation_etape__user_id',
                  'consultation_etape__date_fin',
                  'consultation_etape__consultation__created_at',
              )
              .order_by('consultation_etape__consultation__created_at',
                        'consultation_etape__date_fin', 'id'))

    # Reprise idempotente : une ligne déjà présente pour ce patient et cette
    # option n'est jamais dupliquée. La table venant d'être créée, elle est
    # normalement vide — la lecture est là pour un rejeu manuel.
    deja_presents = {(pid, oid) for pid, oid in
                     Antecedent.objects.values_list('patient_id', 'option_id')}

    vus = set()
    a_creer = []
    for ligne in lignes.iterator(chunk_size=2000):
        patient_id = ligne['consultation_etape__consultation__patient_id']
        libelle = (ligne['option__libelle'] or '').strip()
        cle = (patient_id, libelle.casefold())
        if not libelle or cle in vus:
            continue
        vus.add(cle)
        if (patient_id, ligne['option_id']) in deja_presents:
            continue
        date_valeur = (ligne['consultation_etape__date_fin']
                       or ligne['consultation_etape__consultation__created_at'])
        a_creer.append(Antecedent(
            patient_id=patient_id,
            option_id=ligne['option_id'],
            champ_id=ligne['champ_id'],
            libelle=libelle,
            categorie=ligne['champ__libelle'] or '',
            date_antecedent=date_valeur.date() if date_valeur else None,
            description=MARQUEUR,
            consultation_id=ligne['consultation_etape__consultation_id'],
            passage_id=ligne['consultation_etape__passage_id'],
            consultation_etape_id=None,
            sirccussal_id=ligne[
                'consultation_etape__consultation__patient__sirccussal_id'],
            user_id=ligne['consultation_etape__user_id'],
        ))
        if len(a_creer) >= 500:
            Antecedent.objects.bulk_create(a_creer, batch_size=500)
            a_creer = []
    if a_creer:
        Antecedent.objects.bulk_create(a_creer, batch_size=500)


def oter_reprise(apps, schema_editor):
    """Retire UNIQUEMENT les lignes créées par cette reprise."""
    Antecedent = apps.get_model('CentreMedical', 'AntecedentPatient')
    Antecedent.objects.filter(description=MARQUEUR).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0083_antecedentpatient_and_more'),
    ]

    operations = [
        migrations.RunPython(centraliser, oter_reprise),
    ]
