# -*- coding: utf-8 -*-
"""
Commande Django : prépare l'environnement de la « Feuille des prescriptions » :
- service INFIRMIER + compte infirmier (utilisateurs autorisés) ;
- emplacements (chambre / lit) d'exemple.

Usage :
    python manage.py seed_prescription

Idempotente.
"""
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model

from parametrage.models import Sirccussal, Flocation
from CentreMedical.models import Emplacement

DEFAULT_INFIRMIER_PASSWORD = 'Infirmier@2026'

EMPLACEMENTS = [
    ('EMP-001', 'Chambre 01', 'Lit 01'),
    ('EMP-002', 'Chambre 01', 'Lit 02'),
    ('EMP-003', 'Chambre 02', 'Lit 01'),
    ('EMP-004', 'Chambre 02', 'Lit 02'),
]


class Command(BaseCommand):
    help = 'Crée le service INFIRMIER, un compte infirmier et des emplacements.'

    def handle(self, *args, **options):
        User = get_user_model()
        admin = User.objects.filter(is_superuser=True).first()
        sirccussal, _ = Sirccussal.objects.get_or_create(
            lib='MAIN',
            defaults={'designation': 'Centre Médical Principal', 'adresse': 'Kinshasa, RDC'})

        # 1) Service INFIRMIER
        service, _ = Flocation.objects.get_or_create(
            location='INFIRMIER',
            defaults={'designation': 'INFIRMIER', 'adresse': 'Centre Medical',
                      'typelocation': 'M', 'txchange': 2800.0, 'codesocie': 'CM1'})
        if service.designation != 'INFIRMIER':
            service.designation = 'INFIRMIER'
            service.save(update_fields=['designation'])
        self.stdout.write(self.style.SUCCESS(f'  [OK] Service INFIRMIER prêt'))

        # 2) Compte infirmier
        inf, created = User.objects.get_or_create(
            username='infirmier',
            defaults={'email': 'infirmier@centremedical.com', 'first_name': 'Infirmière',
                      'sexe': 'F', 'is_staff': True})
        if created or not inf.check_password(DEFAULT_INFIRMIER_PASSWORD):
            inf.set_password(DEFAULT_INFIRMIER_PASSWORD)
        inf.surcu = sirccussal
        inf.save()
        inf.affectation.add(service)
        self.stdout.write(self.style.SUCCESS(
            '  [OK] Compte infirmier prêt (infirmier / %s)' % DEFAULT_INFIRMIER_PASSWORD))

        # 3) Emplacements d'exemple
        nb = 0
        for reference, chambre, lit in EMPLACEMENTS:
            _, was_created = Emplacement.objects.get_or_create(
                reference=reference, sirccussal=sirccussal,
                defaults={'chambre': chambre, 'lit': lit,
                          'designation': f'{chambre} — {lit}',
                          'statut': 'LIBRE', 'user': admin})
            nb += 1 if was_created else 0
        self.stdout.write(self.style.SUCCESS(
            f'  [OK] Emplacements prêts ({nb} créé(s), '
            f'{Emplacement.objects.filter(sirccussal=sirccussal).count()} au total)'))
