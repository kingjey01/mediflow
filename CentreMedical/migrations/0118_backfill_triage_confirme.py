from django.db import migrations
from django.db.models import Q

def backfill(apps, schema_editor):
    Passage = apps.get_model('CentreMedical', 'Passage')
    Passage.objects.filter(
        Q(medecin__isnull=False) | Q(infirmiere__isnull=False)
        | Q(statut_venue__in=('EN_SERVICE', 'A_ORIENTER', 'AUTORISEE'))
    ).update(triage_confirme=True)

class Migration(migrations.Migration):
    dependencies = [('CentreMedical', '0117_tache202_triage_confirme')]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
