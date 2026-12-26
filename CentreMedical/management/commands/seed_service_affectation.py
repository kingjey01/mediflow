# -*- coding: utf-8 -*-
"""
Commande Django : crée le service « AFFECTATION » (affectation / prise en charge
des patients) et l'affecte aux utilisateurs de test.

Usage :
    python manage.py seed_service_affectation

Idempotente : relançable sans créer de doublons (get_or_create sur Flocation).
"""
from django.core.management.base import BaseCommand

from parametrage.models import Flocation, CustomUser

DESIGNATION = 'AFFECTATION'


class Command(BaseCommand):
    help = 'Crée le service AFFECTATION (liste des patients / signes vitaux / orientation).'

    def handle(self, *args, **options):
        loc, created = Flocation.objects.get_or_create(
            location=DESIGNATION,
            defaults={
                'designation': DESIGNATION,
                'adresse': 'Centre Medical',
                'typelocation': 'M',
                'txchange': 2800.0,
                'codesocie': 'CM1',
            },
        )
        # S'assurer que la désignation colle au nom du service (pilote le menu)
        if loc.designation != DESIGNATION:
            loc.designation = DESIGNATION
            loc.save(update_fields=['designation'])
        self.stdout.write(self.style.SUCCESS(
            f'Service {DESIGNATION} prêt (%s)' % ('créé' if created else 'existant')
        ))

        # Affecter le service aux utilisateurs de test s'ils existent
        n = 0
        for u in CustomUser.objects.filter(username__in=['testuser', 'admin']):
            if loc not in u.affectation.all():
                u.affectation.add(loc)
                n += 1
        self.stdout.write(self.style.SUCCESS(
            f'{n} utilisateur(s) rattaché(s) au service {DESIGNATION}.'
        ))
