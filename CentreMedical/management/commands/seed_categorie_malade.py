# -*- coding: utf-8 -*-
"""
Commande Django : crée le référentiel « Catégorie malade » (avec ses
référentiels Contrat et Division).

Usage :
    python manage.py seed_categorie_malade

Idempotente : relançable sans créer de doublons (get_or_create).
Les valeurs proposées sont des exemples à adapter au besoin métier réel
(elles sont liées à la succursale existante / créée 'MAIN').
"""
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model

from parametrage.models import Sirccussal
from CentreMedical.models import Contrat, Division, CategorieMalade

# Divisions/structures d'exemple
DIVISIONS = [
    'Bizoubizou',
    'Léon',
    'Autre entreprise',
    'Autre division',
]

# Contrats d'exemple : (code, désignation)
CONTRATS = [
    ('CONV-001', 'Convention de soins – Bizoubizou'),
    ('CONV-002', 'Convention de soins – Léon'),
    ('CONV-003', 'Convention de soins – Autre entreprise'),
]

# Catégories d'exemple : (designation, statut, indice contrat, indice division)
CATEGORIES = [
    ('Patient externe', 'EXTERNE', None, None),
    ('Personnel Bizoubizou', 'AGENT', 0, 0),
    ('Personnel Léon', 'AGENT', 1, 1),
    ('Entreprise Bizoubizou', 'ENTREPRISE', 0, 0),
    ('Entreprise Léon', 'ENTREPRISE', 1, 1),
    ('Autre entreprise', 'ENTREPRISE', 2, 2),
]


class Command(BaseCommand):
    help = 'Peuple le référentiel des catégories de malades (contrats + divisions).'

    def handle(self, *args, **options):
        User = get_user_model()
        user = User.objects.filter(is_superuser=True).first()

        # Succursale de rattachement : réutilise 'MAIN' si présente, sinon la crée.
        sirccussal, _ = Sirccussal.objects.get_or_create(
            lib='MAIN',
            defaults={'designation': 'Centre Médical Principal', 'adresse': 'Kinshasa, RDC'})

        def _base():
            return {'user': user, 'sirccussal': sirccussal}

        # 1) Divisions
        divisions = {}
        for name in DIVISIONS:
            div, _ = Division.objects.get_or_create(
                designation=name, sirccussal=sirccussal,
                defaults=_base())
            divisions[name] = div
        self.stdout.write(self.style.SUCCESS(f'  [OK] {len(divisions)} divisions prêtes'))

        # 2) Contrats
        contrats = {}
        for code, label in CONTRATS:
            ctr, _ = Contrat.objects.get_or_create(
                code=code, sirccussal=sirccussal,
                defaults={'designation': label, **_base()})
            contrats[code] = ctr
        self.stdout.write(self.style.SUCCESS(f'  [OK] {len(contrats)} contrats prêts'))

        # 3) Catégories malades
        created = 0
        for designation, statut, idx_contrat, idx_division in CATEGORIES:
            contrat = contrats[CONTRATS[idx_contrat][0]] if idx_contrat is not None else None
            division = divisions[DIVISIONS[idx_division]] if idx_division is not None else None
            _, was_created = CategorieMalade.objects.get_or_create(
                designation=designation, sirccussal=sirccussal,
                defaults={
                    'statut': statut,
                    'contrat': contrat,
                    'division': division,
                    'actif': True,
                    **_base(),
                })
            created += 1 if was_created else 0
        self.stdout.write(self.style.SUCCESS(
            f'  [OK] Catégories malades prêtes ({created} créée(s), '
            f'{CategorieMalade.objects.filter(sirccussal=sirccussal).count()} au total)'))
