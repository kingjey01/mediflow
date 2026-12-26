# -*- coding: utf-8 -*-
"""
SEED PRODUCTION — Jeu de données complet pour tester l'application en production.

Usage (à exécuter dans le terminal, en production) :
    python manage.py seed_production

Si la base contient déjà des données métier et que vous voulez TOUT réinitialiser :
    python manage.py seed_production --reset

Ce que cela crée (base vide -> application complète et testable) :
  * 1 succursale (Sirccussal)
  * Les 5 postes/services + magasin : RECEPTION, MEDECIN, LABORATOIRE,
    PHARMACIE, AFFECTATION, MAG1
  * 2 comptes de test (identifiants affichés en fin d'exécution)
  * Stock : emballages, familles, classes, tiers, articles
  * Centre médical : médecins (dont le médecin lié au compte), hôpitaux externes,
    patients (chacun avec sa Flocation "compagnon" -> ordonnance / pharmacie),
    consultations (signes vitaux complets), diagnostics, examens + prescriptions,
    résultats, transferts, références, caisse.

Idempotent sur base vide ; protégé contre la double exécution sans --reset.
"""

from django.core.management.base import BaseCommand
from django.core.management import call_command
from django.contrib.auth import get_user_model

from parametrage.models import Sirccussal, Flocation
from CentreMedical.models import Patient, Consultation, Medecin

# Postes / services : (location PK, typelocation)
POSTES = {
    'RECEPTION': 'M',
    'MEDECIN': 'M',
    'LABORATOIRE': 'M',
    'PHARMACIE': 'P',
    'AFFECTATION': 'M',
}

# Mot de passe par défaut (modifiables via les options ou le code)
DEFAULT_ADMIN_PASSWORD = 'Admin@2026'
DEFAULT_USER_PASSWORD = 'Test@2026'


class Command(BaseCommand):
    help = 'Peuple la base avec TOUTES les données de test (production).'

    def add_arguments(self, parser):
        parser.add_argument('--reset', action='store_true',
                            help='Efface les données métier existantes avant de tout recréer.')
        parser.add_argument('--admin-password', default=DEFAULT_ADMIN_PASSWORD,
                            help='Mot de passe du compte admin.')
        parser.add_argument('--user-password', default=DEFAULT_USER_PASSWORD,
                            help='Mot de passe du compte testuser.')

    def handle(self, *args, **options):
        reset = options['reset']
        admin_pwd = options['admin_password']
        user_pwd = options['user_password']

        # Garde-fou anti-doublon : si des consultations existent déjà, exiger --reset
        if Consultation.objects.exists() and not reset:
            self.stdout.write(self.style.ERROR(
                'Des données médicales existent déjà. '
                'Lancez `python manage.py seed_production --reset` pour tout réinitialiser.'))
            return

        # 1) Jeu de données de base (seed)
        self.stdout.write(self.style.WARNING('=== Étape 1/4 : données de base (seed) ==='))
        call_command('seed', clear=reset, verbosity=0)

        # 2) Données d'examens supplémentaires
        self.stdout.write(self.style.WARNING('=== Étape 2/4 : données examens (seed_examens) ==='))
        call_command('seed_examens', verbosity=0)

        # 3) Service AFFECTATION (liste des patients / signes vitaux)
        self.stdout.write(self.style.WARNING('=== Étape 3/4 : service AFFECTATION ==='))
        call_command('seed_service_affectation', verbosity=0)

        # 4) Référentiels : catégories malades + étapes de consultation
        self.stdout.write(self.style.WARNING('=== Étape 4/5 : référentiels ==='))
        call_command('seed_categorie_malade', verbosity=0)
        call_command('seed_etapes_consultation', verbosity=0)
        call_command('seed_decision_consultation', verbosity=0)
        # Référentiel des motifs de passage (tâche 31, lot 4). Sans cet appel,
        # la commande existerait mais ne serait jamais jouée sur une
        # installation neuve, et l'écran de réception refuserait toute venue
        # faute de motif à choisir.
        call_command('seed_motif_passage', verbosity=0)
        call_command('seed_prescription', verbosity=0)

        # 5) Finalisation : succursale, postes, comptes, affectations, Flocations patients
        self.stdout.write(self.style.WARNING('=== Étape 5/5 : finalisation ==='))
        sirccussal = self._assurer_succursale()
        self._assurer_postes()
        self._assurer_comptes(sirccussal, admin_pwd, user_pwd)
        nb_floc = self._assurer_flocations_patients()
        self._resume(admin_pwd, user_pwd, nb_floc)

    # ------------------------------------------------------------------
    def _assurer_succursale(self):
        s, _ = Sirccussal.objects.get_or_create(
            lib='MAIN',
            defaults={'designation': 'Centre Médical Principal', 'adresse': 'Kinshasa, RDC'})
        return s

    def _assurer_postes(self):
        for loc, typeloc in POSTES.items():
            obj, _ = Flocation.objects.get_or_create(
                location=loc,
                defaults={'designation': loc, 'adresse': 'Centre Medical',
                          'typelocation': typeloc, 'txchange': 2800.0, 'codesocie': 'CM1'})
            if obj.designation != loc:
                obj.designation = loc
                obj.save(update_fields=['designation'])
        # Magasin principal (utilisé par le stock)
        Flocation.objects.get_or_create(
            location='MAG1',
            defaults={'designation': 'Magasin Principal', 'adresse': 'Zone Industrielle',
                      'typelocation': 'M', 'txchange': 2800.0, 'codesocie': 'CM1'})

    def _assurer_comptes(self, sirccussal, admin_pwd, user_pwd):
        User = get_user_model()

        admin, created = User.objects.get_or_create(
            username='admin',
            defaults={'email': 'admin@centremedical.com', 'first_name': 'Admin',
                      'sexe': 'M', 'is_staff': True, 'is_superuser': True})
        admin.surcu = sirccussal
        admin.is_staff = True
        admin.is_superuser = True
        admin.set_password(admin_pwd)  # garantir le mot de passe
        admin.save()
        admin.affectation.set(Flocation.objects.filter(location__in=list(POSTES.keys())))

        testuser, _ = User.objects.get_or_create(
            username='testuser',
            defaults={'email': 'test@centremedical.com', 'first_name': 'Test',
                      'sexe': 'M', 'is_staff': True})
        testuser.surcu = sirccussal
        testuser.set_password(user_pwd)
        testuser.save()
        testuser.affectation.set(Flocation.objects.filter(location__in=list(POSTES.keys())))

        # Le médecin "courant" du compte testuser doit rester unique (Dr Jean Mukendi)
        # et l'admin avoir son médecin (Dr Marie Kabongo) si le seed les a créés.
        med_test = Medecin.objects.filter(user_id=testuser.id).first()
        med_admin = Medecin.objects.filter(user_id=admin.id).first()
        self.stdout.write('  [OK] Comptes admin / testuser prêts '
                          '(médecin testuser=%s, admin=%s)'
                          % (med_test.Nom if med_test else '-',
                             med_admin.Nom if med_admin else '-'))

    def _assurer_flocations_patients(self):
        """Chaque patient doit avoir sa Flocation 'compagnon' (id = patient.id,
        type A/E) : c'est ce qui permet l'ordonnance et la pharmacie."""
        n = 0
        for p in Patient.objects.all():
            loc, created = Flocation.objects.get_or_create(
                location=str(p.id)[:50],
                defaults={
                    'designation': (p.nom or '').upper()[:50],
                    'typelocation': 'A' if p.statut == 'AGENT' else 'E',
                    'datejour': p.created_at.strftime('%Y-%m-%d') if p.created_at else None,
                })
            if created:
                n += 1
        return n

    def _resume(self, admin_pwd, user_pwd, nb_floc):
        self.stdout.write(self.style.SUCCESS('=' * 60))
        self.stdout.write(self.style.SUCCESS('SEED PRODUCTION TERMINÉ'))
        self.stdout.write(self.style.SUCCESS('=' * 60))
        self.stdout.write('  Succursale      : Centre Médical Principal')
        self.stdout.write('  Postes          : RECEPTION, MEDECIN, LABORATOIRE, PHARMACIE, AFFECTATION')
        self.stdout.write('  Comptes         :')
        self.stdout.write('      admin    / %s   (super-utilisateur, tous les postes)' % admin_pwd)
        self.stdout.write('      testuser / %s   (postes + médecin Dr Jean Mukendi)' % user_pwd)
        self.stdout.write('  Patients        : %d (Flocations compagnons créées : %d)' % (Patient.objects.count(), nb_floc))
        self.stdout.write('  Médecins        : %d' % Medecin.objects.count())
        self.stdout.write('  Consultations   : %d' % Consultation.objects.count())
        self.stdout.write('  Pour vous connecter, choisissez un poste + la succursale à l\'écran de login.')
