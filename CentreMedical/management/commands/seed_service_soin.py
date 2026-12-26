# -*- coding: utf-8 -*-
"""
Commande Django : crée le référentiel des types / services de soins.

Usage :
    python manage.py seed_service_soin

Idempotente (get_or_create sur le code). Le référentiel est extensible via
l'admin (ServiceSoin) sans toucher au code métier.
"""
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model

from parametrage.models import Sirccussal, Flocation
from CentreMedical.models import ServiceSoin

# (code, désignation affichée)
SERVICES = [
    ('CONSULT_GENERALE', 'Consultation générale'),
    ('CONSULT_SPECIALISEE', 'Consultation spécialisée'),
    ('TRAITEMENT', 'Traitement'),
    ('SOINS_INFIRMIERS', 'Soins infirmiers'),
    ('CONSULTATION_TRAVAIL', 'Consultation médecine du travail'),
]

# Orientations par défaut (modifiables ensuite depuis l'admin Service de soins)
ORIENTATIONS = {
    'CONSULT_GENERALE': ['MEDECIN'],
    'CONSULT_SPECIALISEE': ['MEDECIN'],
    'TRAITEMENT': ['MEDECIN'],
    'SOINS_INFIRMIERS': ['INFIRMIER'],
    'CONSULTATION_TRAVAIL': ['MEDECIN'],
}


class Command(BaseCommand):
    help = 'Peuple le référentiel des types / services de soins.'

    def handle(self, *args, **options):
        User = get_user_model()
        user = User.objects.filter(is_superuser=True).first()
        sirccussal, _ = Sirccussal.objects.get_or_create(
            lib='MAIN',
            defaults={'designation': 'Centre Médical Principal', 'adresse': 'Kinshasa, RDC'})

        created = 0
        for idx, (code, designation) in enumerate(SERVICES, start=1):
            _, was_created = ServiceSoin.objects.get_or_create(
                code=code,
                defaults={
                    'designation': designation,
                    'ordre': idx,
                    'actif': True,
                    'user': user,
                    'sirccussal': sirccussal,
                })
            created += 1 if was_created else 0

        # Orientations par défaut (idempotent : appliqué à chaque exécution)
        flocs = {f.location: f for f in Flocation.objects.filter(location__in=['MEDECIN', 'INFIRMIER'])}
        for code, locs in ORIENTATIONS.items():
            svc = ServiceSoin.objects.filter(code=code).first()
            if svc:
                svc.orientations.set([flocs[l] for l in locs if l in flocs])

        self.stdout.write(self.style.SUCCESS(
            f'  [OK] Services de soins prêts ({created} créé(s), '
            f'{ServiceSoin.objects.filter(actif=True).count()} actifs)'))
