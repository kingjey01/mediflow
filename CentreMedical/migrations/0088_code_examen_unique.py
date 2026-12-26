# TÂCHE 148 — CODE D'EXAMEN UNIQUE (backfill + contrainte).
#
# 1. Les codes existants sont normalisés (casse, espaces) sans être réinventés.
# 2. Un examen sans code — ou dont le code est partagé — reçoit le prochain
#    code libre au format historique `EX001`, `EX002`… Aucun examen n'est créé,
#    supprimé ni fusionné.
# 3. La colonne devient unique et non nulle, ce qui protège l'intégrité même
#    en cas de créations simultanées.
from django.db import migrations, models


def _normaliser(code):
    return ''.join(str(code or '').split()).upper()[:20]


def remplir_codes(apps, schema_editor):
    Examens = apps.get_model('CentreMedical', 'Examens')
    utilises = set()
    maxi = 0
    en_attente = []

    for examen in Examens.objects.all().order_by('id').iterator(chunk_size=500):
        code = _normaliser(examen.code)
        if code and code not in utilises:
            utilises.add(code)
            if code.startswith('EX') and code[2:].isdigit():
                maxi = max(maxi, int(code[2:]))
            if code != (examen.code or ''):
                Examens.objects.filter(pk=examen.pk).update(code=code)
        else:
            en_attente.append(examen.pk)

    suivant = maxi
    for pk in en_attente:
        suivant += 1
        while True:
            code = 'EX%03d' % suivant
            if code not in utilises:
                break
            suivant += 1
        utilises.add(code)
        Examens.objects.filter(pk=pk).update(code=code)


def annuler(apps, schema_editor):
    """Rien à défaire : les codes attribués restent lisibles et uniques."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0087_consommationaccessoire_date_validation_and_more'),
    ]

    operations = [
        migrations.RunPython(remplir_codes, annuler),
        migrations.AlterField(
            model_name='examens',
            name='code',
            field=models.CharField(blank=True, max_length=20, unique=True,
                                   verbose_name='Code examen'),
        ),
    ]
