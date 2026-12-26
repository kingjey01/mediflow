# -*- coding: utf-8 -*-
"""
Commande Django : crée le paramétrage par défaut des étapes de consultation.

Usage :
    python manage.py seed_etapes_consultation

Idempotente : relançable sans créer de doublons (get_or_create).
Les étapes sont rattachées à la succursale existante / 'MAIN'.
L'étape « Diagnostic / Décision thérapeutique » est marquée `diagnostique=True` :
c'est elle qui conserve l'enregistrement final dans la table Diagnostique.
"""
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model

from parametrage.models import Sirccussal
from CentreMedical.models import EtapeConsultation

# Étapes par défaut : (designation, ordre, obligatoire, auto_terminee, diagnostique)
ETAPES = [
    ('Signes vitaux', 10, True, True, False),
    ('Examen clinique', 20, True, False, False),
    ('Diagnostic / Décision thérapeutique', 30, True, False, True),
]


class Command(BaseCommand):
    help = 'Peuple le paramétrage des étapes de consultation.'

    def handle(self, *args, **options):
        User = get_user_model()
        user = User.objects.filter(is_superuser=True).first()
        sirccussal, _ = Sirccussal.objects.get_or_create(
            lib='MAIN',
            defaults={'designation': 'Centre Médical Principal', 'adresse': 'Kinshasa, RDC'})

        created = 0
        for designation, ordre, obligatoire, auto, diag in ETAPES:
            _, was_created = EtapeConsultation.objects.get_or_create(
                designation=designation,
                sirccussal=sirccussal,
                defaults={
                    'description': '',
                    'ordre': ordre,
                    'obligatoire': obligatoire,
                    'actif': True,
                    'auto_terminee': auto,
                    'diagnostique': diag,
                    'user': user,
                })
            created += 1 if was_created else 0

        self.stdout.write(self.style.SUCCESS(
            f'  [OK] Étapes de consultation prêtes ({created} créée(s), '
            f'{EtapeConsultation.objects.filter(sirccussal=sirccussal).count()} au total)'))
