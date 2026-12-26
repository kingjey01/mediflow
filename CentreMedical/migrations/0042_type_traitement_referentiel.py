# -*- coding: utf-8 -*-
"""Le type de traitement passe d'un TEXTE à choix figés à une CLÉ de référentiel.

Aucune donnée n'est perdue :

1. la table `TypeTraitement` est créée ;
2. la clé est ajoutée NULLABLE (`type_traitement_ref`) ;
3. chaque type DÉJÀ UTILISÉ est créé dans le référentiel, puis chaque prescription
   reçoit la clé correspondant à son texte — les valeurs inconnues sont créées
   aussi, pour qu'aucune prescription ne se retrouve sans type ;
4. le texte est retiré, et la clé prend son nom.

La migration est RÉVERSIBLE : le sens inverse recopie le code du référentiel dans
le texte, puis rétablit la colonne texte d'origine.
"""
from django.db import migrations, models
import django.db.models.deletion


# Libellés d'origine des deux types codés en dur (`TYPE_TRAITEMENT`), et la règle
# métier qui était écrite dans le code : un séjour exige un emplacement.
DEFAUTS = {
    'AMBULATOIRE': {'designation': 'Traitement ambulatoire', 'ordre': 10,
                    'exige_emplacement': False},
    'SEJOUR': {'designation': 'Traitement séjour', 'ordre': 20,
               'exige_emplacement': True},
}


def vers_referentiel(apps, schema_editor):
    """Crée le référentiel à partir des valeurs utilisées, puis pose les clés."""
    TypeTraitement = apps.get_model('CentreMedical', 'TypeTraitement')
    PrescriptionMedicale = apps.get_model('CentreMedical', 'PrescriptionMedicale')

    # 1. Les deux types connus, pour que le référentiel soit complet même si
    #    aucune prescription n'en porte encore (base neuve).
    for code, infos in DEFAUTS.items():
        TypeTraitement.objects.get_or_create(
            code=code,
            defaults={'designation': infos['designation'], 'ordre': infos['ordre'],
                      'actif': True, 'exige_emplacement': infos['exige_emplacement']})

    # 2. TOUTES les valeurs réellement présentes en base, y compris celles que le
    #    code ne prévoyait pas : aucune prescription ne doit perdre son type.
    valeurs = (PrescriptionMedicale.objects
               .exclude(type_traitement__isnull=True)
               .exclude(type_traitement='')
               .values_list('type_traitement', flat=True)
               .distinct())
    for valeur in valeurs:
        TypeTraitement.objects.get_or_create(
            code=valeur,
            defaults={'designation': valeur, 'ordre': 100, 'actif': True,
                      'exige_emplacement': False})

    # 3. Report de la clé, prescription par prescription.
    for presc in PrescriptionMedicale.objects.exclude(type_traitement__isnull=True).exclude(type_traitement=''):
        type_obj = TypeTraitement.objects.filter(code=presc.type_traitement).first()
        if type_obj is not None:
            presc.type_traitement_ref = type_obj
            presc.save(update_fields=['type_traitement_ref'])


def vers_texte(apps, schema_editor):
    """Sens inverse : le code du référentiel redevient le texte du champ."""
    PrescriptionMedicale = apps.get_model('CentreMedical', 'PrescriptionMedicale')
    for presc in PrescriptionMedicale.objects.exclude(type_traitement_ref__isnull=True):
        presc.type_traitement = presc.type_traitement_ref.code or ''
        presc.save(update_fields=['type_traitement'])


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0041_consultationetape_passage_and_more'),
    ]

    operations = [
        migrations.CreateModel(
            name='TypeTraitement',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('code', models.CharField(blank=True, max_length=50, null=True, verbose_name='Code')),
                ('designation', models.CharField(blank=True, max_length=150, null=True, verbose_name='Désignation')),
                ('description', models.TextField(blank=True, null=True, verbose_name='Description')),
                ('ordre', models.PositiveIntegerField(default=0, verbose_name='Ordre')),
                ('actif', models.BooleanField(default=True, verbose_name='Actif')),
                ('exige_emplacement', models.BooleanField(default=False, help_text="Le patient est conservé à l'établissement : la prescription exige alors une chambre, et le séjour passe par la feuille de surveillance.", verbose_name='Exige un emplacement (chambre/lit)')),
                ('affectation', models.ForeignKey(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='parametrage.flocation', verbose_name='Affectation (session active)')),
                ('sirccussal', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='parametrage.sirccussal', verbose_name='Succursale')),
                ('user', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='parametrage.customuser')),
            ],
            options={
                'verbose_name': 'Type de traitement',
                'verbose_name_plural': 'Types de traitement',
                'ordering': ['ordre', 'id'],
            },
        ),
        migrations.AddIndex(
            model_name='typetraitement',
            index=models.Index(fields=['sirccussal', 'actif', 'ordre'], name='CentreMedic_sirccus_a7a2c1_idx'),
        ),
        migrations.AddField(
            model_name='prescriptionmedicale',
            name='type_traitement_ref',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                                    related_name='prescriptions', to='CentreMedical.typetraitement',
                                    verbose_name='Type de traitement'),
        ),
        migrations.RunPython(vers_referentiel, vers_texte),
        migrations.RemoveField(
            model_name='prescriptionmedicale',
            name='type_traitement',
        ),
        migrations.RenameField(
            model_name='prescriptionmedicale',
            old_name='type_traitement_ref',
            new_name='type_traitement',
        ),
    ]
