# -*- coding: utf-8 -*-
"""Commande Django : crée l'étape « Antécédents » et son champ MULTI_CHECKBOX.

Usage :
    python manage.py seed_antecedents

Crée, pour chaque succursale :

    Étape « Antécédents »  (récurrente)
      └── Champ « antecedents » (MULTI_CHECKBOX)
            ├── Diabète              ├── Tuberculose
            ├── Hypertension         └── Autre
            ├── Asthme
            ├── Allergie
            └── Chirurgie antérieure

Pourquoi une étape RÉCURRENTE : un patient revient, ses antécédents peuvent
avoir changé — une chirurgie est survenue, une allergie s'est révélée. Chaque
venue produit donc SON enregistrement, et les précédents restent lisibles tels
qu'ils ont été saisis. C'est le mécanisme des suivis qui garantit qu'on
n'écrase jamais l'historique ; l'écran pré-coche les antécédents de la venue
précédente comme CONTEXTE, et le médecin complète ou corrige.

Idempotente : relançable sans créer de doublons, et sans jamais toucher aux
options déjà présentes (on complète, on ne réécrit pas).
"""
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model

from parametrage.models import Sirccussal
from CentreMedical.models import EtapeChamp, EtapeChampOption, EtapeConsultation

# (libellé, ordre) — l'ordre est celui d'affichage à l'écran.
OPTIONS = [
    ('Diabète', 10),
    ('Hypertension', 20),
    ('Asthme', 30),
    ('Allergie', 40),
    ('Chirurgie antérieure', 50),
    ('Tuberculose', 60),
    ('Autre', 70),
]


class Command(BaseCommand):
    help = "Peuple l'étape « Antécédents » et son champ à choix multiples."

    def add_arguments(self, parser):
        parser.add_argument(
            '--succursale', default=None,
            help="Code (lib) d'une seule succursale. Par défaut : toutes.")

    def handle(self, *args, **options):
        User = get_user_model()
        user = User.objects.filter(is_superuser=True).first()

        succursales = Sirccussal.objects.all()
        if options.get('succursale'):
            succursales = succursales.filter(lib=options['succursale'])
        if not succursales.exists():
            self.stdout.write(self.style.WARNING(
                "  Aucune succursale : lancez d'abord seed_etapes_consultation."))
            return

        total = 0
        for surcu in succursales:
            # `filter().first()` et non `get_or_create` : la désignation n'est
            # pas une clé unique, et si deux étapes « Antécédents » coexistent
            # (relances successives, base de recette), `get_or_create` lève
            # « MultipleObjectsReturned » et la commande s'arrête — sans rien
            # dire de ce qu'il faut corriger. On prend la plus ancienne, on la
            # répare, et on le signale.
            etape = (EtapeConsultation.objects
                     .filter(designation='Antécédents', sirccussal=surcu)
                     .order_by('id').first())
            etape_creee = etape is None
            doublons = 0
            if etape_creee:
                etape = EtapeConsultation.objects.create(
                    designation='Antécédents',
                    sirccussal=surcu,
                    description="Antécédents médicaux et chirurgicaux du patient.",
                    ordre=15,
                    obligatoire=False,
                    actif=True,
                    # RÉCURRENTE : un antécédent peut apparaître d'une venue à
                    # l'autre, et chaque suivi doit garder le sien.
                    recurrente=True,
                    user=user)
            else:
                doublons = (EtapeConsultation.objects
                            .filter(designation='Antécédents', sirccussal=surcu)
                            .count() - 1)

            # `recurrente` est RÉTABLI À CHAQUE PASSAGE, et pas seulement à la
            # création : sans cette étape, l'écran n'enregistrerait qu'un seul
            # jeu d'antécédents par consultation et écraserait l'historique à
            # chaque venue — exactement ce que la règle interdit.
            if not etape.recurrente or not etape.actif:
                etape.recurrente = True
                etape.actif = True
                etape.save(update_fields=['recurrente', 'actif', 'updated_at'])

            if doublons:
                self.stdout.write(self.style.WARNING(
                    f'  [ATTENTION] {surcu.designation} : {doublons} étape(s) '
                    f'« Antécédents » en trop (id {etape.id} conservée). '
                    f'Fusionnez-les depuis l\'admin.'))

            champ, _ = EtapeChamp.objects.get_or_create(
                etape=etape,
                code='antecedents',
                defaults={
                    'libelle': 'Antécédents',
                    'type': 'MULTI_CHECKBOX',
                    'aide': "Cochez tout ce qui s'applique. Aucune case n'est "
                            "obligatoire : l'absence d'antécédent est une réponse.",
                    # Jamais obligatoire : « zéro antécédent » est un cas normal,
                    # et un champ bloquant empêcherait de terminer l'étape.
                    'obligatoire': False,
                    'actif': True,
                    'ordre': 10,
                    'user': user,
                    # RATTACHEMENT EXPLICITE À LA SOCIÉTÉ : sans lui, le champ
                    # n'est retrouvé par `filtrer_par_societe` que si le compte
                    # qui lance le seed porte une succursale. Un champ sans
                    # société serait invisible aux écrans de la succursale.
                    'sirccussal': surcu,
                })

            # RÉPARATION DES CHAMPS ANTÉRIEURS : le seed d'origine ne
            # renseignait pas `sirccussal`, si bien que `filtrer_par_societe`
            # pouvait ne pas les retrouver. Le champ reste unique ; on lui
            # ajoute seulement le rattachement qui lui manquait.
            if not champ.sirccussal_id:
                champ.sirccussal = surcu
                champ.save(update_fields=['sirccussal', 'updated_at'])

            for libelle, ordre in OPTIONS:
                _, creee = EtapeChampOption.objects.get_or_create(
                    champ=champ, libelle=libelle,
                    defaults={'ordre': ordre, 'actif': True, 'user': user,
                              'sirccussal': surcu})
                total += 1 if creee else 0

            self.stdout.write(self.style.SUCCESS(
                f'  [OK] {surcu.designation} : étape « Antécédents » et son champ '
                f'({champ.options.count()} option(s))'))

        self.stdout.write(self.style.SUCCESS(
            f'  [OK] Terminé ({total} option(s) créée(s), les autres existaient déjà)'))
