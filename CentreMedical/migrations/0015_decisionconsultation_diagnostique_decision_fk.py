# Migration manuelle : DecisionConsultation (référentiel) + Diagnostique.decision -> FK
# Les anciennes valeurs texte sont conservées : on crée une référence par valeur distincte,
# on relie les diagnostics existants, puis on supprime l'ancienne colonne texte.
from django.db import migrations, models
import django.db.models.deletion


# Décisions canoniques proposées aux nouveaux formulaires (code -> libellé affiché)
CANONICALES = [
    ('INTERNER', 'INTERNER'),
    ('NON_INTERNER', 'NON INTERNER'),
    ('LIBERER', 'LIBERER'),
    ('TRANSFERER', 'TRANSFERER'),
]


def peupler_references(apps, schema_editor):
    DecisionConsultation = apps.get_model('CentreMedical', 'DecisionConsultation')
    Diagnostique = apps.get_model('CentreMedical', 'Diagnostique')

    for idx, (code, designation) in enumerate(CANONICALES):
        DecisionConsultation.objects.get_or_create(
            code=code,
            defaults={'designation': designation, 'ordre': idx + 1, 'actif': True})

    # Une référence (inactive) pour chaque ancienne valeur présente en base,
    # afin que les anciens diagnostics gardent leur signification exacte.
    for row in Diagnostique.objects.values('decision').distinct():
        val = row['decision']
        if not val:
            continue
        DecisionConsultation.objects.get_or_create(
            code=val,
            defaults={'designation': val, 'ordre': 999, 'actif': False})


def assigner_references(apps, schema_editor):
    DecisionConsultation = apps.get_model('CentreMedical', 'DecisionConsultation')
    Diagnostique = apps.get_model('CentreMedical', 'Diagnostique')
    for d in Diagnostique.objects.all():
        if not d.decision:
            continue
        ref = DecisionConsultation.objects.filter(code=d.decision).first()
        if ref:
            d.decision_fk = ref
            d.save(update_fields=['decision_fk'])


class Migration(migrations.Migration):

    dependencies = [
        ('parametrage', '0002_alter_customuser_affectation_alter_customuser_groups_and_more'),
        ('CentreMedical', '0014_consultation_statut_etapeconsultation_and_more'),
    ]

    operations = [
        migrations.CreateModel(
            name='DecisionConsultation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('code', models.CharField(blank=True, max_length=50, null=True, verbose_name='Code')),
                ('designation', models.CharField(blank=True, max_length=150, null=True, verbose_name='Désignation')),
                ('description', models.TextField(blank=True, null=True, verbose_name='Description')),
                ('ordre', models.PositiveIntegerField(default=0, verbose_name='Ordre')),
                ('actif', models.BooleanField(default=True, verbose_name='Actif')),
                ('sirccussal', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='parametrage.sirccussal', verbose_name='Succursale')),
                ('user', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='parametrage.customuser')),
            ],
            options={
                'verbose_name': 'Décision de consultation',
                'verbose_name_plural': 'Décisions de consultation',
                'ordering': ['ordre', 'id'],
            },
        ),
        migrations.RunPython(peupler_references, migrations.RunPython.noop),
        migrations.AddField(
            model_name='diagnostique',
            name='decision_fk',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                    related_name='diagnostiques', to='CentreMedical.decisionconsultation',
                                    verbose_name='Décision', db_column='decision_id'),
        ),
        migrations.RunPython(assigner_references, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name='diagnostique',
            name='decision',
        ),
        migrations.RenameField(
            model_name='diagnostique',
            old_name='decision_fk',
            new_name='decision',
        ),
    ]
