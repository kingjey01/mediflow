# -*- coding: utf-8 -*-
"""
Commande Django : crée le référentiel des décisions médicales finales.

Usage :
    python manage.py seed_decision_consultation

Idempotente (get_or_create sur le code). Les 4 décisions « canoniques » sont
actives (proposées aux nouveaux formulaires). Les anciennes valeurs présentes
en base (lors de la migration texte -> FK) restent liées à l'historique.
"""
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model

from parametrage.models import Sirccussal
from CentreMedical.models import DecisionConsultation

# (code, désignation affichée) — affichage en majuscules conservé
DECISIONS = [
    ('INTERNER', 'INTERNER'),
    ('EN_OBSERVATION', 'EN OBSERVATION'),
    ('NON_INTERNER', 'NON INTERNER'),
    ('LIBERER', 'LIBERER'),
    ('TRANSFERER', 'TRANSFERER'),
    # SORTIE AUTORISÉE : le patient quitte l'établissement sur autorisation. Elle
    # alimente la carte « Patient en sortie autorisée » de l'accueil, qui compte
    # les patients dont la DERNIÈRE décision porte ce code.
    #
    # ELLE N'EST PAS UN DOUBLON DE « LIBERER » : « libéré » est la fin normale du
    # séjour, « sortie autorisée » est une sortie accordée — un départ contre
    # avis médical, une permission, une sortie de courte durée. Les deux sont
    # enregistrées distinctement, et donc comptées distinctement.
    ('SORTIE_AUTORISE', 'SORTIE AUTORISEE'),
]

# Décisions qui conservent le patient dans l'établissement (emplacement requis)
EXIGENT_EMPLACEMENT = {'INTERNER', 'EN_OBSERVATION'}


class Command(BaseCommand):
    help = 'Peuple le référentiel des décisions médicales finales.'

    def handle(self, *args, **options):
        User = get_user_model()
        user = User.objects.filter(is_superuser=True).first()
        sirccussal, _ = Sirccussal.objects.get_or_create(
            lib='MAIN',
            defaults={'designation': 'Centre Médical Principal', 'adresse': 'Kinshasa, RDC'})

        created = 0
        for idx, (code, designation) in enumerate(DECISIONS, start=1):
            _, was_created = DecisionConsultation.objects.get_or_create(
                code=code,
                defaults={
                    'designation': designation,
                    'ordre': idx,
                    'actif': True,
                    'user': user,
                    'sirccussal': sirccussal,
                })
            created += 1 if was_created else 0

        # Marquer les décisions qui conservent le patient (emplacement requis),
        # quelle que soit la succursale de la référence.
        for dc in DecisionConsultation.objects.all():
            attendu = dc.code in EXIGENT_EMPLACEMENT
            if dc.exige_emplacement != attendu:
                dc.exige_emplacement = attendu
                dc.save(update_fields=['exige_emplacement'])

        self.stdout.write(self.style.SUCCESS(
            f'  [OK] Décisions de consultation prêtes ({created} créée(s), '
            f'{DecisionConsultation.objects.filter(actif=True).count()} actives)'))
