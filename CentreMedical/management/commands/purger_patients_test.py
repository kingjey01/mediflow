# -*- coding: utf-8 -*-
"""Purge des patients de TEST et de tout ce qui leur est rattaché.

⚠️  OPÉRATION DESTRUCTIVE ET IRRÉVERSIBLE — prévue pour être lancée sur la base
    de PRODUCTION avant l'ouverture réelle. FAITES UNE SAUVEGARDE AVANT :

        pg_dump -h <hote> -U <user> -d <base> -F c -f sauvegarde_avant_purge.dump

Usage :

    # 1) SIMULATION (par défaut) : n'efface RIEN, affiche ce qui serait supprimé
    python manage.py purger_patients_test

    # 2) suppression réelle (après avoir vérifié la simulation)
    python manage.py purger_patients_test --confirmer

    # options
    python manage.py purger_patients_test --jusqu-au 2026-09-10
    python manage.py purger_patients_test --liste          # liste complète des patients concernés

Le critère par défaut est « enregistré ou arrivé au plus tard le 10 du mois
courant » — patienté supprimé si `date` OU `created_at` est antérieur ou égal.

Ce que la commande fait :

  * elle détermine TOUS les modèles qui dépendent du patient (directement ou par
    chaîne : consultation → prescription → ligne → administration → suivi…) ;
  * elle supprime les ENFANTS D'ABORD, dans l'ordre des dépendances — nécessaire
    car beaucoup de relations sont en SET_NULL et laisseraient sinon des
    enregistrements orphelins pointant dans le vide ;
  * elle supprime aussi les emplacements « compagnon » des patients
    (Flocation créés pour l'ordonnance), mais SEULEMENT s'ils ne sont
    référencés nulle part ailleurs (stock, affectation…) ;
  * tout se fait dans une transaction : en cas d'erreur, rien n'est supprimé.
"""

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from CentreMedical.models import Patient

APPS = ('CentreMedical', 'gestionstock', 'parametrage', 'pointvente')


def modeles_dependants(racine):
    """Modèles qui référencent `racine`, directement ou par une chaîne de FK."""
    cibles = {racine}
    change = True
    while change:
        change = False
        for modele in apps.get_models():
            if modele in cibles or modele._meta.app_label not in APPS:
                continue
            for champ in modele._meta.concrete_fields:
                if champ.is_relation and champ.related_model in cibles:
                    cibles.add(modele)
                    change = True
                    break
    return cibles


def _voisins_referencants(modele, ensemble):
    """Modèles de `ensemble` qui portent une FK vers `modele`."""
    return [m for m in ensemble
            if m is not modele
            and any(c.is_relation and c.related_model is modele for c in m._meta.concrete_fields)]


def ordre_suppression(ensemble):
    """Enfants d'abord : un modèle part quand plus aucun autre ne le référence."""
    restants = set(ensemble)
    ordre = []
    while restants:
        prets = [m for m in restants if not _voisins_referencants(m, restants)]
        if not prets:
            raise CommandError(
                'Référence circulaire entre : %s' % ', '.join(sorted(m.__name__ for m in restants)))
        ordre.extend(sorted(prets, key=lambda m: m.__name__))
        restants -= set(prets)
    return ordre


def champs_vers(modele, ensemble):
    """Champs FK de `modele` pointant vers un modèle de `ensemble`."""
    return [c for c in modele._meta.concrete_fields
            if c.is_relation and c.related_model in ensemble]


class Command(BaseCommand):
    help = 'Supprime les patients de test (et tout leur rattachement). Simulation par défaut.'

    def add_arguments(self, parser):
        parser.add_argument('--jusqu-au', default=None,
                            help='Date limite AAAA-MM-JJ (défaut : le 10 du mois courant).')
        parser.add_argument('--confirmer', action='store_true',
                            help='Exécute réellement la suppression (sinon simple simulation).')
        parser.add_argument('--liste', action='store_true',
                            help='Affiche la liste complète des patients concernés.')

    # ------------------------------------------------------------------
    def handle(self, *args, **options):
        coupure = self._coupure(options['jusqu_au'])
        confirmer = options['confirmer']

        ensemble = modeles_dependants(Patient)
        ordre = ordre_suppression(ensemble)                 # enfants -> parents
        collecte = list(reversed(ordre))                    # parents -> enfants

        patients = (Patient.objects
                    .filter(Q(date__lte=coupure) | Q(created_at__date__lte=coupure))
                    .order_by('id'))
        ids = {Patient: set(patients.values_list('id', flat=True))}

        self.stdout.write(self.style.WARNING(
            '\nPatients enregistrés ou arrivés jusqu\'au %s inclus : %d'
            % (coupure.strftime('%d/%m/%Y'), len(ids[Patient]))))
        if not ids[Patient]:
            self.stdout.write(self.style.SUCCESS('Rien à supprimer.'))
            return
        if options['liste']:
            for p in patients:
                self.stdout.write('   %-6s %-28s date=%s enregistré=%s'
                                  % (p.id, (p.nom or '')[:28], p.date,
                                     p.created_at.strftime('%d/%m/%Y %H:%M') if p.created_at else '-'))

        # Combien de lignes seraient supprimées, par modèle (parents -> enfants)
        for modele in collecte:
            if modele is Patient:
                continue
            liens = champs_vers(modele, ensemble)
            filtre = Q()
            for champ in liens:
                parents = ids.get(champ.related_model)
                if not parents:
                    continue
                filtre |= Q(**{champ.name + '__in': list(parents)})
            if filtre:
                ids[modele] = set(modele.objects.filter(filtre).values_list('id', flat=True))
            else:
                ids[modele] = set()

        self.stdout.write('\n%-38s %8s' % ('table', 'lignes'))
        self.stdout.write('-' * 48)
        total = 0
        for modele in ordre:                                 # affichage : enfants d'abord
            n = len(ids.get(modele, ()))
            total += n
            if n:
                self.stdout.write('%-38s %8d' % (modele.__name__, n))
        self.stdout.write('-' * 48)
        self.stdout.write('%-38s %8d\n' % ('TOTAL', total))

        # Emplacements « compagnon » des patients (utilisés pour l'ordonnance)
        floc = self._flocations_compagnons(ids[Patient])
        self.stdout.write('Emplacements compagnon supprimables : %d'
                          % len(floc) + ('' if not floc else ' (%s)' % ', '.join(map(str, floc[:8]))))

        if not confirmer:
            self.stdout.write(self.style.WARNING(
                '\nSIMULATION — aucune donnée n\'a été supprimée.\n'
                'Pour exécuter réellement :  python manage.py purger_patients_test --confirmer\n'))
            return

        self.stdout.write(self.style.ERROR('\nSuppression en cours…'))
        with transaction.atomic():
            for modele in ordre:
                lignes = ids.get(modele)
                if not lignes:
                    continue
                if modele is Patient:
                    objets = Patient.objects.filter(id__in=list(lignes))
                else:
                    objets = modele.objects.filter(id__in=list(lignes))
                supprimes = objets.delete()[0]
                self.stdout.write('   %-38s %8d' % (modele.__name__, supprimes))
            if floc:
                from parametrage.models import Flocation
                n = Flocation.objects.filter(location__in=list(floc)).delete()[0]
                self.stdout.write('   %-38s %8d' % ('Flocation (compagnons)', n))

        reste = Patient.objects.filter(
            Q(date__lte=coupure) | Q(created_at__date__lte=coupure)).count()
        self.stdout.write(self.style.SUCCESS('\nTerminé. Patients concernés restants : %d' % reste))

    # ------------------------------------------------------------------
    def _coupure(self, valeur):
        if valeur:
            try:
                return timezone.datetime.strptime(valeur, '%Y-%m-%d').date()
            except ValueError:
                raise CommandError('Date invalide : %s (format attendu AAAA-MM-JJ)' % valeur)
        aujourd = timezone.localdate()
        return aujourd.replace(day=10)

    def _flocations_compagnons(self, patients_ids):
        """Flocation « compagnon » d'un patient, seulement si non utilisés ailleurs.

        Ces emplacements portent l'identifiant du patient (les patients les ont
        créés pour leur ordonnance). On vérifie qu'aucun autre modèle ne les
        référence (stock, affectation d'un utilisateur…).
        """
        from parametrage.models import Flocation
        candidats = Flocation.objects.filter(location__in=[str(i) for i in patients_ids])
        if not candidats:
            return []
        referenceurs = [m for m in apps.get_models()
                        if m._meta.app_label in APPS
                        and any(c.is_relation and c.related_model is Flocation
                                for c in m._meta.concrete_fields)]
        utilisables = []
        for loc in candidats:
            utilise = False
            for modele in referenceurs:
                for champ in champs_vers(modele, {Flocation}):
                    try:
                        if modele.objects.filter(**{champ.name: loc}).exists():
                            utilise = True
                            break
                    except Exception:
                        continue
                if utilise:
                    break
            if not utilise:
                utilisables.append(loc.location)
        return utilisables
