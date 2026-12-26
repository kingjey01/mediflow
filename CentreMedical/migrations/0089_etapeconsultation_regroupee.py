# TÂCHE — regroupement dynamique du bilan clinique.
#
# 1. Ajoute `EtapeConsultation.regroupee`, paramétrable PAR SUCCURSALE/SOCIÉTÉ
#    depuis l'admin (la fiche porte déjà `sirccussal`).
# 2. Reprise initiale : les SEPT PREMIÈRES étapes actives de chaque succursale,
#    par `ordre` puis identifiant, sont cochées. Aucune étape n'est créée,
#    supprimée ni renommée.
from django.db import migrations, models


SEPT = 7


def regrouper_les_sept_premieres(apps, schema_editor):
    Etape = apps.get_model('CentreMedical', 'EtapeConsultation')
    succursales = set(
        Etape.objects.exclude(sirccussal__isnull=True)
        .values_list('sirccussal_id', flat=True).distinct())
    for succursale_id in succursales:
        ids = list(
            Etape.objects.filter(sirccussal_id=succursale_id, actif=True)
            .order_by('ordre', 'id').values_list('id', flat=True)[:SEPT])
        if ids:
            Etape.objects.filter(id__in=ids).update(regroupee=True)

    # Étapes historiques sans succursale : même règle, appliquée séparément.
    ids = list(
        Etape.objects.filter(sirccussal__isnull=True, actif=True)
        .order_by('ordre', 'id').values_list('id', flat=True)[:SEPT])
    if ids:
        Etape.objects.filter(id__in=ids).update(regroupee=True)


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0088_code_examen_unique'),
    ]

    operations = [
        migrations.AddField(
            model_name='etapeconsultation',
            name='regroupee',
            field=models.BooleanField(
                default=False,
                help_text="Les étapes cochées s'affichent ensemble dans une "
                          "seule interface défilante.",
                verbose_name="Regrouper dans le bilan clinique"),
        ),
        migrations.RunPython(regrouper_les_sept_premieres,
                             migrations.RunPython.noop),
    ]
