# -*- coding: utf-8 -*-
"""Référentiel des types de traitement (tâche 52, §12).

Le référentiel ne contenait que deux types : `AMBULATOIRE` et `SEJOUR`. La règle
métier en demande cinq, et c'est le TYPE qui décide si une prescription relève du
suivi infirmier ou d'une simple ordonnance.

  Suivi infirmier : PREMIER_SOIN, OBSERVATION, HOSPITALISATION, AMBULATOIRE
  Ordonnance seule : EXTERNE — et tout type qui n'est pas l'un des quatre

DEUX PRÉCAUTIONS, et chacune protège une donnée de production :

  * `get_or_create` — la migration est REJOUABLE. `AMBULATOIRE` existe déjà : il
    est retrouvé, jamais recréé, et sa désignation n'est pas touchée.

  * `SEJOUR` est DÉSACTIVÉ, pas supprimé. Il porte TROIS prescriptions en
    production ; le référentiel prévoit exactement ce mécanisme — un type
    désactivé ne se choisit plus dans le formulaire, mais il reste lisible sur
    les ordonnances qui le portent. Aucune donnée existante n'est modifiée.

Les types sont créés dans les sociétés où le référentiel vit DÉJÀ : un type sans
société serait invisible au médecin, `filtrer_par_societe` l'écartant.
"""
from django.db import migrations

# (code, désignation, ordre). L'ordre fixe la position dans le formulaire.
TYPES_A_CREER = [
    ('PREMIER_SOIN', 'Premiers soins', 10),
    ('OBSERVATION', 'Observation', 20),
    ('HOSPITALISATION', 'Hospitalisation', 30),
    ('AMBULATOIRE', 'Traitement ambulatoire', 40),
    ('EXTERNE', 'Externe', 50),
]

# Types dont le suivi n'est plus infirmier : désactivés, jamais supprimés.
TYPES_A_DESACTIVER = ('SEJOUR',)


def creer_les_types(apps, schema_editor):
    TypeTraitement = apps.get_model('CentreMedical', 'TypeTraitement')

    societes = sorted(set(TypeTraitement.objects
                          .values_list('sirccussal_id', flat=True)))
    for societe_id in societes:
        for code, designation, ordre in TYPES_A_CREER:
            TypeTraitement.objects.get_or_create(
                code=code, sirccussal_id=societe_id,
                defaults={'designation': designation, 'ordre': ordre, 'actif': True})
        TypeTraitement.objects.filter(
            code__in=TYPES_A_DESACTIVER, sirccussal_id=societe_id
        ).update(actif=False)


def retirer_les_types(apps, schema_editor):
    """Retour arrière : retire les types AJOUTÉS, réactive ceux désactivés.

    `AMBULATOIRE` n'est PAS supprimé — il existait avant cette migration. Et si
    une prescription porte l'un des types ajoutés, la clé `PROTECT` fera échouer
    la suppression : c'est voulu, on ne retire pas un type en usage.
    """
    TypeTraitement = apps.get_model('CentreMedical', 'TypeTraitement')
    TypeTraitement.objects.filter(
        code__in=[c for c, _, _ in TYPES_A_CREER if c != 'AMBULATOIRE']
    ).delete()
    TypeTraitement.objects.filter(code__in=TYPES_A_DESACTIVER).update(actif=True)


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0053_prescriptionligne_injectable'),
        ('parametrage', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(creer_les_types, retirer_les_types),
    ]
