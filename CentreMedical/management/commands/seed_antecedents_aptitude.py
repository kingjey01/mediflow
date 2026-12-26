# -*- coding: utf-8 -*-
"""Commande Django : complète les antécédents de la fiche d'aptitude.

Usage :
    python manage.py seed_antecedents_aptitude
    python manage.py seed_antecedents_aptitude --succursale MAIN

Elle ajoute, à TOUS les champs d'étape `antecedents` de la base, les options
imprimées sur la fiche papier de médecine du travail :

    HTA, Diabète, Cardiopathie, Maladie respiratoire, Asthme,
    Maladie neurologique, Maladie rénale, Maladie hépatique,
    Troubles locomoteurs, Troubles visuels, Troubles auditifs, Allergies,
    Aucun antécédent chirurgical, Antécédent chirurgical,
    Aucun traumatisme / accident, Accident du travail,
    Accident de la circulation, Autre traumatisme, Autre.

IDEMPOTENTE ET NON DESTRUCTIVE :
  * un libellé déjà présent n'est jamais recréé ;
  * un libellé ÉQUIVALENT déjà présent est RÉUTILISÉ au lieu d'être dupliqué
    (« HTA » -> « Hypertension », « Allergies » -> « Allergie »,
    « Antécédent chirurgical » -> « Chirurgie antérieure »,
    « Autre traumatisme » -> « Autres traumatismes »). Les fiches historiques
    qui portent déjà ces options restent donc lisibles ;
  * aucun libellé existant n'est renommé ni supprimé ;
  * les options nouvelles sont ajoutées à la fin de chaque champ, sans
    réordonner les options déjà enregistrées.

Les options sont rattachées à la succursale de leur ÉTAPE, comme le reste du
référentiel. Relançable sans créer de doublon.
"""
import re
import unicodedata

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db.models import Max

from CentreMedical.models import EtapeChamp, EtapeChampOption
from parametrage.models import Sirccussal


# (libellé de la fiche papier, libellé équivalent déjà utilisé dans le projet)
ANTECEDENTS_PAPIER = [
    ('HTA', 'Hypertension'),
    ('Diabète', 'Diabète'),
    ('Cardiopathie', 'Cardiopathie'),
    ('Maladie respiratoire', 'Maladie respiratoire'),
    ('Asthme', 'Asthme'),
    ('Maladie neurologique', 'Maladie neurologique'),
    ('Maladie rénale', 'Maladie rénale'),
    ('Maladie hépatique', 'Maladie hépatique'),
    ('Troubles locomoteurs', 'Troubles locomoteurs'),
    ('Troubles visuels', 'Troubles visuels'),
    ('Troubles auditifs', 'Troubles auditifs'),
    ('Allergies', 'Allergie'),
    ('Aucun antécédent chirurgical', None),
    ('Antécédent chirurgical', 'Chirurgie antérieure'),
    ('Aucun traumatisme / accident', None),
    ('Accident du travail', 'Accident du travail'),
    ('Accident de la circulation', 'Accident de la circulation'),
    ('Autre traumatisme', 'Autres traumatismes'),
    ('Autre', 'Autre'),
]


def _cle(libelle):
    """Clé de comparaison tolérante : accents, casse, espaces multiples."""
    texte = unicodedata.normalize('NFKD', libelle or '')
    texte = texte.encode('ascii', 'ignore').decode('ascii')
    return re.sub(r'\s+', ' ', texte).strip().lower()


class Command(BaseCommand):
    help = ("Ajoute les antécédents de la fiche d'aptitude aux champs "
            "« antecedents » existants, sans doublon.")

    def add_arguments(self, parser):
        parser.add_argument(
            '--succursale', default=None,
            help="Code (lib) d'une seule succursale. Par défaut : toutes.")

    def handle(self, *args, **options):
        User = get_user_model()
        user = User.objects.filter(is_superuser=True).first()

        champs = EtapeChamp.objects.filter(code='antecedents').order_by('id')
        if options.get('succursale'):
            code = options['succursale']
            succursale = Sirccussal.objects.filter(lib=code).first()
            if succursale is None:
                self.stdout.write(self.style.ERROR(
                    "  Succursale introuvable : %s" % code))
                return
            champs = champs.filter(etape__sirccussal=succursale)

        champs = list(champs)
        if not champs:
            self.stdout.write(self.style.WARNING(
                "  Aucun champ « antecedents » : lancez d'abord "
                "`seed_antecedents` (ou `seed_medecine_travail`)."))
            return

        total_crees = 0
        total_reutilises = 0

        for champ in champs:
            existants = {_cle(option.libelle): option
                         for option in champ.options.all()}
            prochain = (champ.options.aggregate(maxi=Max('ordre'))['maxi'] or 0)
            surcu = champ.sirccussal or (champ.etape.sirccussal
                                         if champ.etape_id else None)

            crees = 0
            reutilises = 0
            for libelle, equivalent in ANTECEDENTS_PAPIER:
                # Le libellé exact OU son équivalent déjà présent suffit : on
                # ne crée jamais un second concept pour la même information.
                if _cle(libelle) in existants:
                    reutilises += 1
                    continue
                if equivalent and _cle(equivalent) in existants:
                    reutilises += 1
                    continue

                prochain += 10
                EtapeChampOption.objects.create(
                    champ=champ,
                    libelle=libelle,
                    ordre=prochain,
                    actif=True,
                    user=user,
                    sirccussal=surcu,
                )
                crees += 1
                existants[_cle(libelle)] = True

            total_crees += crees
            total_reutilises += reutilises
            self.stdout.write(
                "  [OK] champ %s (%s) : %d créé(s), %d déjà présent(s"
                " ou équivalent(s)"
                % (champ.id,
                   (surcu.designation if surcu is not None else 'sans société'),
                   crees, reutilises))

        self.stdout.write(self.style.SUCCESS(
            "  [OK] Terminé : %d option(s) créée(s), %d réutilisée(s)."
            % (total_crees, total_reutilises)))
