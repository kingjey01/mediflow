# -*- coding: utf-8 -*-
"""
SEED TEST PARCOURS COMPLET (démo) :
Reception -> Affectation -> Medecin -> Infirmier

Usage :
    python manage.py seed_test_parcours

Idempotent (get_or_create sur des identifiants stables 'DEMO-'/'parcours-…').
Crée/garantit :
  * Succursale + services (RECEPTION, AFFECTATION, MEDECIN, INFIRMIER…)
  * Comptes : admin, reception, affectation, medecin (Dr), infirmier
  * Référentiels : décisions (avec exige_emplacement), étapes de consultation,
    emplacements
  * Patients démo + une consultation DU JOUR avec étapes pour le médecin
  * Une consultation terminée + prescription + rapport infirmier de démonstration

Fin d'exécution : affiche les identifiants et le parcours à tester.
"""
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.utils import timezone
from datetime import datetime

from parametrage.models import Sirccussal, Flocation
from CentreMedical.models import (
    DecisionConsultation, EtapeConsultation, ConsultationEtape, Emplacement,
    Medecin, Patient, Consultation, Diagnostique, PrescriptionMedicale,
    RapportSurveillanceInfirmiere,
)

POSTES = {
    'RECEPTION': 'M',
    'AFFECTATION': 'M',
    'MEDECIN': 'M',
    'LABORATOIRE': 'M',
    'PHARMACIE': 'P',
    'INFIRMIER': 'M',
}

DECISIONS = [
    ('INTERNER', 'INTERNER', True),
    ('EN_OBSERVATION', 'EN OBSERVATION', True),
    ('NON_INTERNER', 'NON INTERNER', False),
    ('LIBERER', 'LIBERER', False),
    ('TRANSFERER', 'TRANSFERER', False),
]

ETAPES = [
    ('Signes vitaux', True, False),
    ('Examen clinique', False, False),
    ('Diagnostic / Décision thérapeutique', False, True),
]

COMPTES = [
    ('admin', 'Admin@2026', True, ['RECEPTION', 'AFFECTATION', 'MEDECIN', 'LABORATOIRE', 'PHARMACIE', 'INFIRMIER']),
    ('reception', 'Reception@2026', False, ['RECEPTION']),
    ('affectation', 'Affectation@2026', False, ['AFFECTATION']),
    ('medecin', 'Medecin@2026', False, ['MEDECIN']),
    ('infirmier', 'Infirmier@2026', False, ['INFIRMIER']),
]


class Command(BaseCommand):
    help = 'Peuple une base de démonstration pour tester tout le parcours de soins.'

    def handle(self, *args, **options):
        User = get_user_model()
        surcu, _ = Sirccussal.objects.get_or_create(
            lib='MAIN',
            defaults={'designation': 'Centre Médical Principal', 'adresse': 'Kinshasa, RDC'})

        admin = User.objects.filter(is_superuser=True).first() or User.objects.filter(username='admin').first()

        # 1) Services
        services = {}
        for code, typ in POSTES.items():
            loc, _ = Flocation.objects.get_or_create(
                location=code,
                defaults={'designation': code, 'adresse': 'Centre Medical',
                          'typelocation': typ, 'txchange': 2800.0, 'codesocie': 'CM1'})
            if loc.designation != code:
                loc.designation = code
                loc.save(update_fields=['designation'])
            services[code] = loc
        self.stdout.write(self.style.SUCCESS('  [OK] Services prêts'))

        # 2) Décisions (avec exige_emplacement)
        for code, designation, exige in DECISIONS:
            dec, _ = DecisionConsultation.objects.get_or_create(
                code=code, defaults={'designation': designation, 'actif': True})
            dec.designation = designation
            dec.actif = True
            dec.exige_emplacement = exige
            dec.save(update_fields=['designation', 'actif', 'exige_emplacement'])
        self.stdout.write(self.style.SUCCESS('  [OK] Décisions prêtes'))

        # 3) Étapes de consultation
        for designation, auto, diagnostique in ETAPES:
            etape, _ = EtapeConsultation.objects.get_or_create(
                designation=designation, sirccussal=surcu,
                defaults={'actif': True, 'obligatoire': True,
                          'auto_terminee': auto, 'diagnostique': diagnostique})
            etape.actif = True
            etape.auto_terminee = auto
            etape.diagnostique = diagnostique
            etape.ordre = ETAPES.index((designation, auto, diagnostique)) + 1
            etape.sirccussal = surcu
            etape.save(update_fields=['actif', 'auto_terminee', 'diagnostique', 'ordre', 'sirccussal'])
        self.stdout.write(self.style.SUCCESS('  [OK] Étapes de consultation prêtes'))

        # 4) Emplacements
        emplacements = []
        for i in range(1, 5):
            ref = f'EMP-D{i}'
            chambre = f'Chambre 0{i}' if i <= 9 else f'Chambre {i}'
            lit = f'Lit 0{i}' if i <= 9 else f'Lit {i}'
            em, _ = Emplacement.objects.get_or_create(
                reference=ref, sirccussal=surcu,
                defaults={'chambre': chambre, 'lit': lit, 'designation': f'{chambre} — {lit}',
                          'statut': 'LIBRE'})
            emplacements.append(em)

        # 5) Comptes + service
        medecin_user = None
        for username, pwd, is_admin, postes in COMPTES:
            u, created = User.objects.get_or_create(username=username)
            u.is_staff = True
            u.is_superuser = is_admin
            u.sexe = u.sexe or 'M'
            u.surcu = surcu
            u.first_name = u.first_name or username.capitalize()
            u.set_password(pwd)
            u.save()
            u.affectation.set([services[p] for p in postes if p in services])
            if username == 'medecin':
                medecin_user = u
        self.stdout.write(self.style.SUCCESS('  [OK] Comptes prêts'))

        # 6) Médecin (Dr) lié au compte 'medecin'
        dr, _ = Medecin.objects.get_or_create(
            Nom='Dr. Parcours Test', sirccussal=surcu,
            defaults={'Specialite': 'MEDICAL', 'grade': 'Généraliste', 'fonction': 'Médecin',
                      'statue': True, 'user': medecin_user})
        dr.user = medecin_user
        dr.statue = True
        dr.save(update_fields=['user', 'statue'])

        # 7) Patients démo
        def patient(nom):
            return Patient.objects.get_or_create(
                nom=nom, sirccussal=surcu,
                defaults={'sexe': 'M', 'date_nais': '1990-01-15', 'etat_civil': 'M',
                          'telephone': '0800000000', 'email': 'DEMO' + str(abs(hash(nom)) % 9999),
                          'nationalite': 'CONGOLAISE', 'commune': 'GOMBE', 'ville': 'KINSHASA',
                          'user': admin or medecin_user})[0]

        p_reception = patient('DEMO RECEPTION')
        p_consult = patient('DEMO CONSULT MEDECIN')
        p_infirmier = patient('DEMO CONSULT INFIRMIER')

        # 8) Consultation du jour (pour le médecin) avec étapes snapshot
        cons_dujour = Consultation.objects.filter(numeFiche='DEMO-FICHE-JOUR').first()
        if not cons_dujour:
            cons_dujour = Consultation.objects.create(
                numeFiche='DEMO-FICHE-JOUR', patient=p_consult, medecin=dr,
                temperature='37.0', tention='12/8', poids='70', taille='175',
                pouls='72', saturation='98', frequence_respiratoire='16',
                niveau_urgence='FAIBLE', sirccussal=surcu, user=medecin_user,
                created_at=timezone.now())
            cons_dujour.created_at = timezone.now()
            cons_dujour.save(update_fields=['created_at'])
        self._creer_etapes_snapshot(cons_dujour)

        # 9) Consultation terminée + décision + prescription + rapport (démo infirmier)
        cons_demo_inf = Consultation.objects.filter(numeFiche='DEMO-FICHE-INF').first()
        if not cons_demo_inf:
            cons_demo_inf = Consultation.objects.create(
                numeFiche='DEMO-FICHE-INF', patient=p_infirmier, medecin=dr,
                temperature='38.2', tention='16/10', poids='80',
                niveau_urgence='MOYEN', statut='TERMINEE', sirccussal=surcu, user=medecin_user)
        self._creer_etapes_snapshot(cons_demo_inf)
        # marquer toutes les étapes terminées
        ConsultationEtape.objects.filter(consultation=cons_demo_inf).update(statut='TERMINEE')
        cons_demo_inf.statut = 'TERMINEE'
        cons_demo_inf.save(update_fields=['statut'])

        interner = DecisionConsultation.objects.get(code='INTERNER')
        diag_inf = Diagnostique.objects.filter(consultation=cons_demo_inf).first()
        if not diag_inf:
            diag_inf = Diagnostique.objects.create(
                patient=p_infirmier, consultation=cons_demo_inf,
                diagnostique='HTA - Surveillance', decision=interner,
                user=medecin_user, sirccussal=surcu)
        else:
            diag_inf.decision = interner
            diag_inf.save(update_fields=['decision'])

        inf_user = User.objects.get(username='infirmier')
        presc = PrescriptionMedicale.objects.filter(consultation=cons_demo_inf).first()
        if not presc:
            presc = PrescriptionMedicale.objects.create(
                consultation=cons_demo_inf, prescription='Perfusion + contrôle TA toutes les 4h.',
                medecin=dr, infirmiere=inf_user, emplacement=emplacements[0],
                user=medecin_user, sirccussal=surcu)
            emplacements[0].statut = 'OCCUPE'
            emplacements[0].save(update_fields=['statut'])
        rapport = RapportSurveillanceInfirmiere.objects.filter(prescription=presc).first()
        if not rapport:
            RapportSurveillanceInfirmiere.objects.create(
                prescription=presc, consultation=cons_demo_inf, patient=p_infirmier,
                infirmiere=inf_user, donnees='TA 16/10, céphalées',
                actions='Repos, contrôle TA toutes les 4h',
                resultats='TA stable après 1ère prise', user=inf_user, sirccussal=surcu)

        self.stdout.write(self.style.SUCCESS('=' * 62))
        self.stdout.write(self.style.SUCCESS('SEED TEST PARCOURS TERMINÉ'))
        self.stdout.write(self.style.SUCCESS('=' * 62))
        self.stdout.write('  Succursale : Centre Médical Principal')
        self.stdout.write('  Comptes (poste à choisir au login) :')
        for username, pwd, is_admin, postes in COMPTES:
            self.stdout.write('      %s / %s   -> %s' % (username, pwd, ', '.join(postes)))
        self.stdout.write('')
        self.stdout.write('  Parcours à tester :')
        self.stdout.write('   1) reception  -> Enregistrement Malade (patient DEMO RECEPTION existe)')
        self.stdout.write('   2) affectation-> Liste des patients -> Signes vitaux (crée la consultation)')
        self.stdout.write('   3) medecin    -> Consultation (du jour) : patient DEMO CONSULT MEDECIN à terminer')
        self.stdout.write('                    (Examen clinique -> Diagnostic/Décision) puis Proposer un traitement')
        self.stdout.write('   4) infirmier  -> Liste des prescriptions (démo) -> Observation -> rapport')
        self.stdout.write('                    -> Liste des rapports infirmiers -> Voir / Imprimer')

    def _creer_etapes_snapshot(self, consult):
        """Recrée le snapshot des étapes actives (diagnostic forcé en dernier)."""
        if ConsultationEtape.objects.filter(consultation=consult).exists():
            return
        etapes = list(EtapeConsultation.objects.filter(actif=True).order_by('ordre', 'id'))
        diag = sorted([e for e in etapes if e.diagnostique], key=lambda e: (e.ordre, e.id))
        autres = sorted([e for e in etapes if not e.diagnostique], key=lambda e: (e.ordre, e.id))
        ordered = autres + diag
        now = timezone.now()
        for pos, e in enumerate(ordered, start=1):
            auto = e.auto_terminee
            ConsultationEtape.objects.create(
                consultation=consult, etape=e, ordre=pos,
                statut='TERMINEE' if auto else 'EN_ATTENTE',
                date_debut=now if auto else None, date_fin=now if auto else None,
                user_id=consult.user_id, sirccussal=consult.sirccussal)
        suivant = ConsultationEtape.objects.filter(consultation=consult, statut='EN_ATTENTE').order_by('ordre', 'id').first()
        if suivant:
            suivant.statut = 'EN_COURS'
            suivant.date_debut = now
            suivant.save(update_fields=['statut', 'date_debut'])
