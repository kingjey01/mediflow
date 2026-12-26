# Parcours distinct « Consultation médecine du travail ».
#
# Le service est un RÉFÉRENTIEL par succursale (`ServiceSoin`), comme tous les
# autres services de soins. La migration le crée pour chaque succursale
# existante, sans créer de consultation ni de fiche : le triage peut désormais
# orienter un patient vers ce parcours.
from django.db import migrations


CODE = 'CONSULTATION_TRAVAIL'
DESIGNATION = 'Consultation médecine du travail'


def creer_service(apps, schema_editor):
    Sirccussal = apps.get_model('parametrage', 'Sirccussal')
    ServiceSoin = apps.get_model('CentreMedical', 'ServiceSoin')
    for succursale in Sirccussal.objects.all():
        ServiceSoin.objects.get_or_create(
            sirccussal=succursale, code=CODE,
            defaults={'designation': DESIGNATION, 'actif': True, 'ordre': 18})


def retirer_service(apps, schema_editor):
    ServiceSoin = apps.get_model('CentreMedical', 'ServiceSoin')
    ServiceSoin.objects.filter(code=CODE).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0090_ficheaptitudephysique_anamnese_complementaire_and_more'),
    ]

    operations = [
        migrations.RunPython(creer_service, retirer_service),
    ]
