# -*- coding: utf-8 -*-
"""Commande Django : prépare le référentiel de la médecine du travail (tâche 117).

Usage :
    python manage.py seed_medecine_travail

Crée, de façon IDEMPOTENTE, et sans jamais écraser une donnée existante :

  * le SERVICE de soins « Aptitude physique / médecine du travail » ;
  * les MOTIFS de passage de la fiche papier (Embauche, Périodique, Reprise,
    Changement de poste, À la demande, Autre) et leur rattachement au service ;
  * les CATALOGUES de risques professionnels et d'EPI ;
  * les options d'antécédents manquantes de l'étape « Antécédents ».

PÉRIMÈTRE : une ligne de référentiel par SOCIÉTÉ. `filtrer_par_societe` rend un
élément visible dans toutes les succursales de sa société ; créer le service
dans chaque succursale produirait des doublons visibles partout.

Les motifs et options déjà présents ne sont ni renommés ni supprimés : on
COMPLÈTE. C'est la règle des seeds du projet (voir `seed_antecedents`).
"""
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model

from parametrage.models import Sirccussal, Flocation, succursales_de
from CentreMedical.models import (EPI, EtapeChamp, EtapeChampOption,
                                  EtapeConsultation, MotifPassage,
                                  RisqueProfessionnel, ServiceSoin)

# Service qui identifie une consultation d'aptitude physique.
SERVICE_CODE = 'APTITUDE_PHYSIQUE'
SERVICE_DESIGNATION = 'Aptitude physique / Médecine du travail'

# (code, libellé, ordre). Les codes sont préfixés pour ne pas heurter les
# motifs généraux existants (« AUTRE » existe déjà dans le référentiel).
MOTIFS = [
    ('APT_EMBAUCHE', 'Embauche', 10),
    ('APT_PERIODIQUE', 'Périodique', 20),
    ('APT_REPRISE', 'Reprise', 30),
    ('APT_CHANGEMENT_POSTE', 'Changement de poste', 40),
    ('APT_A_DEMANDE', 'À la demande', 50),
    ('APT_AUTRE', 'Autre', 60),
]

RISQUES = [
    ('RISQ_BRUIT', 'Bruit', 10),
    ('RISQ_POUSSIERES', 'Poussières', 20),
    ('RISQ_CHIMIQUES', 'Produits chimiques', 30),
    ('RISQ_BIOLOGIQUES', 'Agents biologiques', 40),
    ('RISQ_RAYONNEMENTS', 'Rayonnements', 50),
    ('RISQ_MANUTENTION', 'Manutention', 60),
    ('RISQ_HAUTEUR', 'Travail en hauteur', 70),
    ('RISQ_CONDUITE', 'Conduite / engins', 80),
    ('RISQ_NUIT', 'Travail de nuit', 90),
    ('RISQ_MACHINES', 'Machines', 100),
    ('RISQ_ECRAN', 'Écran', 110),
    ('RISQ_PSYCHOSOCIAUX', 'Risques psychosociaux', 120),
]

EPIS = [
    ('EPI_CASQUE', 'Casque', 10),
    ('EPI_LUNETTES', 'Lunettes', 20),
    ('EPI_MASQUE', 'Masque', 30),
    ('EPI_GANTS', 'Gants', 40),
    ('EPI_CHAUSSURES', 'Chaussures', 50),
    ('EPI_AUDITIVE', 'Protection auditive', 60),
    ('EPI_HARNAIS', 'Harnais', 70),
    ('EPI_AUTRE', 'Autre', 80),
]

# Options de la fiche papier ABSENTES du seed d'origine. « Hypertension »
# couvre déjà « HTA » et « Chirurgie antérieure » couvre « Antécédents
# chirurgicaux » : on ne crée pas de doublons de concept.
ANTECEDENTS_AJOUTES = [
    ('Cardiopathie', 80),
    ('Maladie respiratoire', 90),
    ('Maladie neurologique', 100),
    ('Maladie rénale', 110),
    ('Maladie hépatique', 120),
    ('Troubles locomoteurs', 130),
    ('Troubles visuels', 140),
    ('Troubles auditifs', 150),
    ('Traumatismes', 160),
    ('Accident du travail', 170),
    ('Accident de la circulation', 180),
    ('Autres traumatismes', 190),
]


class Command(BaseCommand):
    help = "Prépare le référentiel de la médecine du travail (service, motifs, risques, EPI)."

    def add_arguments(self, parser):
        parser.add_argument(
            '--succursale', default=None,
            help="Code (lib) d'une seule succursale. Par défaut : toutes les sociétés.")

    def handle(self, *args, **options):
        User = get_user_model()
        user = User.objects.filter(is_superuser=True).first()

        succursales = Sirccussal.objects.all()
        if options.get('succursale'):
            succursales = succursales.filter(lib=options['succursale'])
        if not succursales.exists():
            self.stdout.write(self.style.WARNING(
                "  Aucune succursale : lancez d'abord les seeds de base."))
            return

        # Une succursale de référence par société : le référentiel est visible
        # dans tous les sites de la société, pas seulement dans celui-ci.
        references = {}
        for succ in succursales.order_by('societe_id', 'id'):
            # Une succursale SANS société ne partage pas son référentiel :
            # `succursales_de` retombe alors sur elle seule. La regrouper par
            # `societe_id=None` avec d'autres sites les priverait du service ;
            # on la traite donc comme sa propre référence.
            cle = succ.societe_id if succ.societe_id else ('succ', succ.id)
            references.setdefault(cle, succ)

        floc_med = Flocation.objects.filter(location='MEDECIN').first()

        total_motifs = total_risques = total_epi = total_options = 0

        for societe_id, succ in references.items():
            service, cree = ServiceSoin.objects.get_or_create(
                code=SERVICE_CODE,
                sirccussal=succ,
                defaults={
                    'designation': SERVICE_DESIGNATION,
                    'ordre': 90,
                    'actif': True,
                    'user': user,
                })
            if not cree and not service.actif:
                service.actif = True
                service.save(update_fields=['actif', 'updated_at'])
            if floc_med is not None:
                service.orientations.add(floc_med)

            for code, designation, ordre in MOTIFS:
                motif, cree = MotifPassage.objects.get_or_create(
                    code=code, sirccussal=succ,
                    defaults={'designation': designation, 'ordre': ordre,
                              'actif': True, 'user': user})
                motif.services.add(service)
                total_motifs += 1 if cree else 0

            for modele, entrees, compteur in (
                    (RisqueProfessionnel, RISQUES, 'risques'),
                    (EPI, EPIS, 'epi')):
                for code, designation, ordre in entrees:
                    _, cree = modele.objects.get_or_create(
                        code=code, sirccussal=succ,
                        defaults={'designation': designation, 'ordre': ordre,
                                  'actif': True, 'user': user})
                    if cree:
                        if compteur == 'risques':
                            total_risques += 1
                        else:
                            total_epi += 1

            # Options d'antécédents : TOUTES les étapes « Antécédents » de la
            # société, et pas seulement la première. Deux succursales peuvent
            # en avoir chacune une ; l'écran doit proposer le même catalogue
            # partout. N'en compléter qu'une laissait l'autre à six options —
            # la cause du défaut constaté en tâche 120.
            etapes_antecedents = (EtapeConsultation.objects
                                  .filter(designation__iexact='Antécédents',
                                          sirccussal__in=succursales_de(succ))
                                  .order_by('id'))
            for etape in etapes_antecedents:
                champ, _ = EtapeChamp.objects.get_or_create(
                    etape=etape, code='antecedents',
                    defaults={'libelle': 'Antécédents',
                              'type': 'MULTI_CHECKBOX', 'ordre': 10,
                              'actif': True, 'obligatoire': False,
                              'user': user,
                              'sirccussal': etape.sirccussal})
                # Réparation : un champ antérieur sans société reste retrouvé
                # par son ÉTAPE, mais on lui pose le rattachement.
                if not champ.sirccussal_id:
                    champ.sirccussal = etape.sirccussal
                    champ.save(update_fields=['sirccussal', 'updated_at'])
                for libelle, ordre in ANTECEDENTS_AJOUTES:
                    _, cree = EtapeChampOption.objects.get_or_create(
                        champ=champ, libelle=libelle,
                        defaults={'ordre': ordre, 'actif': True,
                                  'user': user,
                                  'sirccussal': etape.sirccussal})
                    total_options += 1 if cree else 0

        self.stdout.write(self.style.SUCCESS(
            "  [OK] Médecine du travail prête : service « %s », "
            "%d motif(s), %d risque(s), %d EPI, %d option(s) d'antécédents "
            "créés." % (SERVICE_DESIGNATION, total_motifs, total_risques,
                        total_epi, total_options)))
