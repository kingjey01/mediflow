# -*- coding: utf-8 -*-
"""TÂCHE 128 — suivi des lots à la réception.

AJOUTS SEULEMENT, TOUS NULLABLES : les mouvements et livraisons déjà
enregistrés restent valides, sans numéro de lot ni date d'expiration inventés.
Aucune donnée existante n'est reprise ni réécrite.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('gestionstock', '0010_societe_cachet'),
    ]

    operations = [
        migrations.AddField(
            model_name='fmvts',
            name='numero_lot',
            field=models.CharField(blank=True, max_length=50, null=True,
                                   verbose_name='Numéro de lot'),
        ),
        migrations.AddField(
            model_name='fmvts',
            name='date_expiration',
            field=models.DateField(blank=True, null=True,
                                   verbose_name="Date d'expiration"),
        ),
        migrations.AddField(
            model_name='fmvts',
            name='date_reception',
            field=models.DateField(blank=True, null=True,
                                   verbose_name='Date de réception'),
        ),
        migrations.AddField(
            model_name='fdetlivraison',
            name='numero_lot',
            field=models.CharField(blank=True, max_length=50, null=True,
                                   verbose_name='Numéro de lot'),
        ),
        migrations.AddField(
            model_name='fdetlivraison',
            name='date_expiration',
            field=models.DateField(blank=True, null=True,
                                   verbose_name="Date d'expiration"),
        ),
    ]
