# -*- coding: utf-8 -*-
"""
Seed COMPLET de test en production — « tout le scénario possible ».

Couvre l'ensemble du parcours développé :
    Réception (patient + service de soins) → Affectation (signes vitaux +
    douleur + médecin OU infirmière) → Consultation → Prescription multi‑lignes
    (moments MATIN/MIDI/SOIR + durée) → Administration & Suivi (avec relève) →
    Observation (fiche de surveillance liée moment + statuts) → Traitement
    infirmier ambulatoire + observations → supervision médecin.

Usage :
    python manage.py seed_test_complet

Rejouable : il nettoie d'abord les données de démonstration « PROD TEST »
puis recrée un jeu complet.
"""
from datetime import date, datetime, time, timedelta

from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.utils import timezone

from parametrage.models import Sirccussal, Flocation
from CentreMedical.models import (
    Patient, Medecin, Consultation, ServiceSoin, CategorieMalade,
    PrescriptionMedicale, PrescriptionLigne, AdministrationMedicament,
    SuiviAdministration, RapportSurveillanceInfirmiere,
    TraitementInfirmier, ObservationInfirmiere,
    DecisionConsultation, EtapeConsultation,
)

USER = get_user_model()
TAG = 'PROD TEST '

LOCATIONS = ['RECEPTION', 'AFFECTATION', 'MEDECIN', 'LABORATOIRE', 'PHARMACIE', 'INFIRMIER']


class Command(BaseCommand):
    help = 'Crée un jeu de démonstration complet couvrant tout le scénario métier.'

    def _log(self, msg):
        self.stdout.write(self.style.SUCCESS('  [OK] ' + msg))

    def handle(self, *args, **options):
        # ------------------------------------------------------------------
        # 0. Succursale + postes (Flocation)
        # ------------------------------------------------------------------
        sirccussal, _ = Sirccussal.objects.get_or_create(
            lib='MAIN', defaults={'designation': 'Centre Médical Principal', 'adresse': 'Kinshasa, RDC'})
        flocs = {}
        for code in LOCATIONS:
            f, _ = Flocation.objects.get_or_create(location=code, defaults={'designation': code})
            f.designation = code
            f.save(update_fields=['designation'])
            flocs[code] = f
        self._log('succursale + postes prêts')

        # ------------------------------------------------------------------
        # 0b. Nettoyage des données de démonstration précédentes
        # ------------------------------------------------------------------
        Patient.objects.filter(nom__startswith=TAG).delete()
        USER.objects.filter(username__in=['prod_admin', 'prod_reception', 'prod_affectation',
                                          'prod_medecin', 'prod_infirmier', 'prod_infirmier2']).delete()
        self._log('anciennes données « PROD TEST » nettoyées')

        # ------------------------------------------------------------------
        # 1. Comptes
        # ------------------------------------------------------------------
        def mk_user(username, password, first, last, locations, superuser=False):
            u, _ = USER.objects.get_or_create(username=username)
            u.first_name = first
            u.last_name = last
            u.set_password(password)
            u.is_active = True
            u.is_staff = superuser
            u.is_superuser = superuser
            u.surcu = sirccussal
            u.save()
            u.affectation.clear()
            for loc in locations:
                u.affectation.add(flocs[loc])
            return u

        creds = {
            'prod_admin':      ('Prod@2026', 'Admin', 'Système', LOCATIONS, True),
            'prod_reception':  ('Prod@2026', 'Réception', 'Centre', ['RECEPTION'], False),
            'prod_affectation':('Prod@2026', 'Affectation', 'Centre', ['AFFECTATION'], False),
            'prod_medecin':    ('Prod@2026', 'Dr Prod', 'Médecin', ['MEDECIN'], False),
            'prod_infirmier':  ('Prod@2026', 'Prod', 'Infirmière', ['INFIRMIER'], False),
            'prod_infirmier2': ('Prod@2026', 'Prod', 'Infirmière2', ['INFIRMIER'], False),
        }
        users = {k: mk_user(k, *v) for k, v in creds.items()}
        self._log('comptes créés (mot de passe commun : Prod@2026)')

        # ------------------------------------------------------------------
        # 2. Référentiels : catégories, services + orientations, décisions, étapes
        # ------------------------------------------------------------------
        for i, cat in enumerate(['Patient externe', 'Personnel centre', 'Entreprise centre']):
            CategorieMalade.objects.get_or_create(designation=cat,
                                                  defaults={'statut': ['EXTERNE', 'AGENT', 'ENTREPRISE'][i],
                                                            'actif': True, 'sirccussal': sirccussal, 'user': users['prod_admin']})

        services_specs = [
            ('CONSULT_GENERALE', 'Consultation générale', ['MEDECIN']),
            ('CONSULT_SPECIALISEE', 'Consultation spécialisée', ['MEDECIN']),
            ('TRAITEMENT', 'Traitement', ['MEDECIN']),
            ('SOINS_INFIRMIERS', 'Soins infirmiers', ['INFIRMIER']),
        ]
        services = {}
        for code, des, orients in services_specs:
            s, _ = ServiceSoin.objects.get_or_create(code=code, defaults={
                'designation': des, 'actif': True, 'sirccussal': sirccussal, 'user': users['prod_admin']})
            s.designation = des
            s.actif = True
            s.save(update_fields=['designation', 'actif'])
            s.orientations.set([flocs[o] for o in orients])
            services[code] = s
        self._log('services de soins + orientations prêts')

        for i, (code, des) in enumerate([
                ('INTERNER', 'INTERNER'), ('EN_OBSERVATION', 'EN OBSERVATION'),
                ('LIBERER', 'LIBERER'), ('TRANSFERER', 'TRANSFERER')], start=1):
            DecisionConsultation.objects.get_or_create(code=code, defaults={
                'designation': des, 'ordre': i, 'actif': True, 'exige_emplacement': code in ('INTERNER', 'EN_OBSERVATION'),
                'sirccussal': sirccussal, 'user': users['prod_admin']})

        # Étapes d'une consultation médicale (diagnostique toujours en dernier) — ne
        # modifie pas les étapes déjà paramétrées sur la succursale.
        if not EtapeConsultation.objects.filter(sirccussal=sirccussal).exists():
            EtapeConsultation.objects.create(designation='Examen clinique', ordre=1, obligatoire=True, actif=True,
                                             auto_terminee=False, diagnostique=False, sirccussal=sirccussal,
                                             user=users['prod_admin'])
            EtapeConsultation.objects.create(designation='Diagnostic / Décision', ordre=2, obligatoire=True, actif=True,
                                             auto_terminee=False, diagnostique=True, sirccussal=sirccussal,
                                             user=users['prod_admin'])
        self._log('référentiels (catégories/services/décisions/étapes) prêts')

        # ------------------------------------------------------------------
        # 3. Médecin
        # ------------------------------------------------------------------
        medecin, _ = Medecin.objects.get_or_create(user=users['prod_medecin'], defaults={
            'Nom': 'Dr Prod Médecin', 'Specialite': 'GENERALISTE', 'statue': True,
            'daily_quota': 20, 'sirccussal': sirccussal})
        self._log('médecin prêt')

        # ------------------------------------------------------------------
        # 4. Patients (chaque parcours)
        # ------------------------------------------------------------------
        aujourd = timezone.localdate()

        def make_patient(nom, sexe, date_nais, service, plainte, nb=1):
            p = Patient.objects.create(
                nom=TAG + nom, sexe=sexe, statut='EXTERNE', etat_civil='Célibataire',
                date_nais=date_nais, nationalite='CONGOLAISE', ville='KINSHASA', commune='GOMBE',
                service_soin=services[service], plainte=plainte, telephone='+243000000000',
                email='%03d/%s/%s' % (Patient.objects.count() + 1, aujourd.strftime('%y'), nom[:3].upper()),
                user=users['prod_reception'], sirccussal=sirccussal)
            if nb > 1:
                for _ in range(nb - 1):
                    Patient.objects.create(
                        nom=TAG + nom, sexe=sexe, statut='EXTERNE', etat_civil='Célibataire',
                        date_nais=date_nais, nationalite='CONGOLAISE', service_soin=services[service],
                        plainte=plainte, email='%03d/%s/%s' % (Patient.objects.count() + 1, aujourd.strftime('%y'), nom[:3].upper()),
                        user=users['prod_reception'], sirccussal=sirccussal)
            return p

        p_consult = make_patient('CONSULT GENERAL', 'M', '1980-04-12', 'CONSULT_GENERALE',
                                 'Fièvre et céphalées depuis 2 jours ; douleur thoracique modérée')
        p_nurse = make_patient('SOINS INFIRMIER', 'F', '1995-09-03', 'SOINS_INFIRMIERS',
                               'Plaie au bras gauche nécessitant des soins')
        make_patient('AUTRE MEDECIN', 'M', '1975-01-01', 'CONSULT_SPECIALISEE', 'Plainte longue de démonstration pour le Voir plus.', 2)
        self._log('patients créés')

        # ------------------------------------------------------------------
        # 5. Consultations (signes vitaux + niveau douleur)
        # ------------------------------------------------------------------
        def make_consult(patient, medecin, infirmiere, statut, douleur, jours_avant=0):
            dt = timezone.now() - timedelta(days=jours_avant)
            return Consultation.objects.create(
                patient=patient, medecin=medecin if medecin else None, infirmiere=infirmiere,
                numeFiche=patient.email, temperature='37.2', tention='12/8', poids='70', taille='175',
                pouls='72', saturation='98', frequence_respiratoire='16', etat_general='Bon état',
                niveau_urgence='FAIBLE', niveau_douleur=douleur, statut=statut,
                user=users['prod_affectation'], sirccussal=sirccussal)

        c_consult = make_consult(p_consult, medecin, None, 'TERMINEE', '4')
        c_nurse = make_consult(p_nurse, medecin, users['prod_infirmier'], 'EN_COURS', '2', jours_avant=0)
        self._log('consultations prêtes')

        # ------------------------------------------------------------------
        # 6. Prescription multi-lignes + Administration + Observation + Suivi
        # ------------------------------------------------------------------
        j = aujourd
        presc = PrescriptionMedicale.objects.create(
            consultation=c_consult, medecin=medecin, infirmiere=users['prod_infirmier'],
            user=users['prod_medecin'], sirccussal=sirccussal)
        l1 = PrescriptionLigne.objects.create(prescription=presc, medicament='Amoxicilline 500mg',
                                              quantite='1 boîte', posologie='1 cp', frequence='MATIN,MIDI,SOIR',
                                              duree_jours=1)
        l2 = PrescriptionLigne.objects.create(prescription=presc, medicament='Paracétamol 1g',
                                              quantite='1 plaquette', posologie='1 cp si fièvre',
                                              frequence='MATIN,SOIR', duree_jours=1)
        l3 = PrescriptionLigne.objects.create(prescription=presc, medicament='Vitamine C',
                                              quantite='1 tube', posologie='1/jour', frequence='MATIN', duree_jours=1)
        presc.prescription = '\n'.join('- ' + x for x in [l1.medicament, l2.medicament, l3.medicament])
        presc.save(update_fields=['prescription'])

        # Observation (fiche de surveillance) du MATIN -> autorise le suivi MATIN
        obs = RapportSurveillanceInfirmiere.objects.create(
            prescription=presc, consultation=c_consult, patient=p_consult, infirmiere=users['prod_infirmier'],
            date=timezone.make_aware(datetime.combine(j, time(8, 0))), moment='MATIN',
            donnees='Patient stable, TA 12/8, pas d’allergie connue.',
            actions='Surveillance matinale + administration du traitement.',
            resultats='Médicaments administrés.', user=users['prod_infirmier'], sirccussal=sirccussal)

        def add_suivi(ligne, d, moment, statut, motif='', infirmiere=None, observation=None):
            adm, _ = AdministrationMedicament.objects.get_or_create(ligne=ligne, date=d, moment=moment, ordre=1)
            SuiviAdministration.objects.create(
                administration=adm, infirmiere=infirmiere or users['prod_infirmier'], statut=statut,
                motif=motif or None, observation_fiche=observation,
                user_id=(infirmiere or users['prod_infirmier']).id, sirccussal=sirccussal)

        # Matin : 3 lignes effectuées (rattachées à l'observation MATIN)
        add_suivi(l1, j, 'MATIN', 'EFFECTUE', observation=obs)
        add_suivi(l2, j, 'MATIN', 'EFFECTUE', observation=obs)
        add_suivi(l3, j, 'MATIN', 'EFFECTUE', observation=obs)
        # Midi : observation MIDI + l1 effectuée
        obs_midi = RapportSurveillanceInfirmiere.objects.create(
            prescription=presc, consultation=c_consult, patient=p_consult, infirmiere=users['prod_infirmier'],
            date=timezone.make_aware(datetime.combine(j, time(13, 0))), moment='MIDI',
            donnees='Patient stable', actions='Administration midi', resultats='Bien toléré',
            user=users['prod_infirmier'], sirccussal=sirccussal)
        add_suivi(l1, j, 'MIDI', 'EFFECTUE', observation=obs_midi)
        # Soir : observation SOIR ; infirmier -> NON EFFECTUE (fin de garde) puis
        # relève EFFECTUE par infirmier2 (les 2 événements restent dans l'historique)
        obs_soir = RapportSurveillanceInfirmiere.objects.create(
            prescription=presc, consultation=c_consult, patient=p_consult, infirmiere=users['prod_infirmier'],
            date=timezone.make_aware(datetime.combine(j, time(18, 0))), moment='SOIR',
            donnees='Fin de garde', actions='Reprise par collègue', resultats='',
            user=users['prod_infirmier'], sirccussal=sirccussal)
        add_suivi(l2, j, 'SOIR', 'NON_EFFECTUE', motif='Fin de garde', infirmiere=users['prod_infirmier'], observation=obs_soir)
        add_suivi(l2, j, 'SOIR', 'EFFECTUE', infirmiere=users['prod_infirmier2'], observation=obs_soir)
        self._log('prescription + administration + observation + suivi/relève prêts')

        # ------------------------------------------------------------------
        # 7. Traitement infirmier ambulatoire + observation (module soins)
        # ------------------------------------------------------------------
        t = TraitementInfirmier.objects.create(
            consultation=c_nurse, infirmiere=users['prod_infirmier'],
            traitement='Pansement + surveillance de la plaie', statut='EN_COURS',
            user=users['prod_affectation'], sirccussal=sirccussal)
        ObservationInfirmiere.objects.create(
            traitement=t, infirmiere=users['prod_infirmier'], soin_effectue='Pansement refait, désinfection',
            dose='', observation='Plaie propre, pas de signe d’infection', remarque='Revérifier demain',
            date_soin=timezone.now(), resultat='REALISE', user=users['prod_infirmier'], sirccussal=sirccussal)
        self._log('traitement infirmier + observation prêts')

        # ------------------------------------------------------------------
        # 8. Récapitulatif
        # ------------------------------------------------------------------
        self.stdout.write(self.style.MIGRATE_HEADING(
            '\n=== Jeu de démonstration PROD TEST prêt ==='))
        self.stdout.write('Comptes (mot de passe : Prod@2026) — choisis le poste au login :')
        self.stdout.write('  prod_admin / prod_reception / prod_affectation / prod_medecin / prod_infirmier / prod_infirmier2')
        self.stdout.write(f'Patients : {Patient.objects.filter(nom__startswith=TAG).count()} | '
                          f'Consultations : {Consultation.objects.filter(patient__nom__startswith=TAG).count()} | '
                          f'Prescriptions : {PrescriptionMedicale.objects.filter(consultation__patient__nom__startswith=TAG).count()}')
