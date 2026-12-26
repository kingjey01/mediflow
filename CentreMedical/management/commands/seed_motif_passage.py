# -*- coding: utf-8 -*-
"""
Commande Django : crée le référentiel des motifs de passage.

Usage :
    python manage.py seed_motif_passage

Idempotente (get_or_create sur le code). Le référentiel est extensible via
l'admin (MotifPassage) sans toucher au code métier.

Un motif de passage répond à « pourquoi le patient revient-il aujourd'hui ? ».
Il ne remplace pas la plainte initiale, qui reste portée par le patient
(`Patient.plainte`) : le motif appartient à la VENUE, la plainte à l'épisode.
"""
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model

from parametrage.models import Sirccussal
from CentreMedical.models import MotifPassage

# (code, désignation affichée) — mêmes valeurs que la migration 0034, qui les
# crée pour que le rattrapage des passages historiques ait un motif à poser.
MOTIFS = [
    ('CONSULTATION_INITIALE', 'Consultation initiale'),
    ('RESULTATS', "Récupération des résultats d'examens"),
    ('CONTROLE', 'Contrôle médical'),
    ('SUIVI', 'Suivi'),
    ('REEVALUATION', 'Réévaluation'),
    ('AUTRE', 'Autre'),
]


class Command(BaseCommand):
    help = 'Peuple le référentiel des motifs de passage.'

    def handle(self, *args, **options):
        User = get_user_model()
        user = User.objects.filter(is_superuser=True).first()
        sirccussal, _ = Sirccussal.objects.get_or_create(
            lib='MAIN',
            defaults={'designation': 'Centre Médical Principal', 'adresse': 'Kinshasa, RDC'})

        created = 0
        for idx, (code, designation) in enumerate(MOTIFS, start=1):
            _, was_created = MotifPassage.objects.get_or_create(
                code=code,
                defaults={
                    'designation': designation,
                    'ordre': idx,
                    'actif': True,
                    'user': user,
                    'sirccussal': sirccussal,
                })
            created += 1 if was_created else 0

        self.stdout.write(self.style.SUCCESS(
            f'  [OK] Motifs de passage prêts ({created} créé(s), '
            f'{MotifPassage.objects.filter(actif=True).count()} actifs)'))
