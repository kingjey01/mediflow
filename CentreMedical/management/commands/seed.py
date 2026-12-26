"""
Commande Django pour peupler la base de données avec des données de test.
Usage: python manage.py seed [--clear]
"""

from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.utils import timezone
from decimal import Decimal
import random
from datetime import datetime, timedelta

# Import des modèles
from parametrage.models import Sirccussal, Flocation, CustomUser
from CentreMedical.models import (
    Patient, Medecin, Consultation, Transfert, Diagnostique,
    TypeExamen, Examens, ExamEffectuez, ResultatPatient,
    Reference, Caisse, DecisionConsultation
)
from gestionstock.models import (
    Femballage, Ffamilles, Fclasse, Farticle, Ftiers
)


class Command(BaseCommand):
    help = 'Peuple la base de données avec des données de test'

    def add_arguments(self, parser):
        parser.add_argument(
            '--clear',
            action='store_true',
            help='Supprime les données existantes avant de créer les nouvelles',
        )

    def handle(self, *args, **options):
        self.stdout.write(self.style.WARNING('=== SEED: Création des données de test ==='))
        
        if options['clear']:
            self.clear_data()
        
        # Créer les données dans l'ordre des dépendances
        sirccussal = self.create_sirccussal()
        user = self.create_user(sirccussal)
        location = self.create_location()
        
        # Gestion Stock
        emballages = self.create_emballages(user, sirccussal)
        familles = self.create_familles(user, sirccussal)
        classes = self.create_classes(user, sirccussal)
        tiers = self.create_tiers(user, sirccussal)
        articles = self.create_articles(user, sirccussal, familles, classes, emballages, location)
        
        # Centre Médical
        medecins = self.create_medecins(user, sirccussal)
        patients = self.create_patients(user, sirccussal)
        types_examens = self.create_types_examens(user, sirccussal)
        examens = self.create_examens(user, sirccussal, types_examens)
        consultations = self.create_consultations(user, sirccussal, patients, medecins)
        diagnostiques = self.create_diagnostiques(user, sirccussal, patients, consultations)
        exams_effectues = self.create_examens_effectues(user, sirccussal, patients, examens, consultations)
        resultats = self.create_resultats(user, sirccussal, patients, exams_effectues)
        transferts = self.create_transferts(user, sirccussal, consultations, medecins)
        
        # Caisse
        references = self.create_references(user, sirccussal, consultations, exams_effectues)
        caisses = self.create_caisses(user, sirccussal, patients, references)
        
        self.stdout.write(self.style.SUCCESS('=== SEED: Terminé avec succès! ==='))

    def clear_data(self):
        """Supprime les données existantes"""
        self.stdout.write(self.style.WARNING('Suppression des données existantes...'))
        
        # Supprimer dans l'ordre inverse des dépendances
        Caisse.objects.all().delete()
        Reference.objects.all().delete()
        ResultatPatient.objects.all().delete()
        ExamEffectuez.objects.all().delete()
        Transfert.objects.all().delete()
        Diagnostique.objects.all().delete()
        Consultation.objects.all().delete()
        Examens.objects.all().delete()
        TypeExamen.objects.all().delete()
        Patient.objects.all().delete()
        Medecin.objects.all().delete()
        Farticle.objects.all().delete()
        Ftiers.objects.all().delete()
        Fclasse.objects.all().delete()
        Ffamilles.objects.all().delete()
        Femballage.objects.all().delete()
        
        self.stdout.write(self.style.SUCCESS('Données supprimées.'))

    def create_sirccussal(self):
        """Crée une succursale de test"""
        sirccussal, created = Sirccussal.objects.get_or_create(
            lib='MAIN',
            defaults={
                'designation': 'Centre Médical Principal',
                'adresse': '123 Avenue de la Santé, Kinshasa'
            }
        )
        if created:
            self.stdout.write(f'  [OK] Succursale creee: {sirccussal.designation}')
        return sirccussal

    def create_user(self, sirccussal):
        """Crée un utilisateur de test"""
        User = get_user_model()
        user, created = User.objects.get_or_create(
            username='testuser',
            defaults={
                'email': 'test@centremedical.com',
                'first_name': 'Test',
                'last_name': 'User',
                'sexe': 'M',
                'surcu': sirccussal,
                'is_staff': True,
            }
        )
        if created:
            user.set_password('testpass123')
            user.save()
            self.stdout.write(f'  [OK] Utilisateur cree: {user.username}')
        return user

    def create_location(self):
        """Crée un magasin/location de test"""
        location, created = Flocation.objects.get_or_create(
            location='MAG1',
            defaults={
                'designation': 'Magasin Principal',
                'adresse': 'Zone Industrielle',
                'typelocation': 'M',
                'txchange': 2800.0
            }
        )
        if created:
            self.stdout.write(f'  [OK] Location creee: {location.designation}')
        return location

    def create_emballages(self, user, sirccussal):
        """Crée des emballages de test"""
        emballages_data = [
            ('BTE', 'Boîte'),
            ('PCS', 'Pièce'),
            ('PLQ', 'Plaquette'),
            ('FLC', 'Flacon'),
            ('AMP', 'Ampoule'),
            ('SAC', 'Sachet'),
            ('TUB', 'Tube'),
        ]
        emballages = []
        for code, designation in emballages_data:
            emb, created = Femballage.objects.get_or_create(
                emballage=code,
                defaults={
                    'designation': designation,
                    'user': user,
                    'sirccussal': sirccussal
                }
            )
            emballages.append(emb)
        self.stdout.write(f'  [OK] {len(emballages)} emballages créés')
        return emballages

    def create_familles(self, user, sirccussal):
        """Crée des familles de produits"""
        familles_data = [
            ('MED', 'Médicaments'),
            ('CON', 'Consommables'),
            ('EQP', 'Équipements'),
            ('LAB', 'Produits Laboratoire'),
        ]
        familles = []
        for code, designation in familles_data:
            fam, created = Ffamilles.objects.get_or_create(
                famille=code,
                defaults={
                    'designation': designation,
                    'user': user,
                    'sirccussal': sirccussal
                }
            )
            familles.append(fam)
        self.stdout.write(f'  [OK] {len(familles)} familles créées')
        return familles

    def create_classes(self, user, sirccussal):
        """Crée des classes de produits"""
        classes_data = [
            ('A', 'Classe A - Haute valeur'),
            ('B', 'Classe B - Valeur moyenne'),
            ('C', 'Classe C - Faible valeur'),
        ]
        classes = []
        for code, designation in classes_data:
            cls, created = Fclasse.objects.get_or_create(
                classe=code,
                defaults={
                    'designation': designation,
                    'user': user,
                    'sirccussal': sirccussal
                }
            )
            classes.append(cls)
        self.stdout.write(f'  [OK] {len(classes)} classes créées')
        return classes

    def create_tiers(self, user, sirccussal):
        """Cree des tiers (fournisseurs/clients)"""
        tiers_data = [
            ('FOUR001', 'Fournisseur Pharma Congo', 'F', 'FOURNISSEUR'),
            ('FOUR002', 'Laboratoires Africains', 'F', 'FOURNISSEUR'),
            ('FOUR003', 'Medical Supplies SARL', 'F', 'FOURNISSEUR'),
            ('CLI001', 'Hopital General', 'C', 'CLIENT'),
            ('CLI002', 'Clinique Saint-Jean', 'C', 'CLIENT'),
        ]
        tiers = []
        for code, nom, type_t, nature in tiers_data:
            tier, created = Ftiers.objects.update_or_create(
                tiers=code,
                defaults={
                    'nompostnom': nom,
                    'typetiers': type_t,
                    'nature': nature,
                    'adresse': 'Kinshasa, RDC',
                    'user': user,
                    'sirccussal': sirccussal
                }
            )
            tiers.append(tier)
        self.stdout.write(f'  [OK] {len(tiers)} tiers crees')
        return tiers

    def create_articles(self, user, sirccussal, familles, classes, emballages, location):
        """Crée des articles/produits de test"""
        articles_data = [
            ('ART0001', 'Paracétamol 500mg', 2.50, 5.00, 100),
            ('ART0002', 'Amoxicilline 250mg', 5.00, 10.00, 50),
            ('ART0003', 'Ibuprofène 400mg', 3.00, 6.00, 80),
            ('ART0004', 'Vitamine C 1000mg', 4.00, 8.00, 120),
            ('ART0005', 'Aspirine 100mg', 1.50, 3.00, 200),
            ('ART0006', 'Oméprazole 20mg', 6.00, 12.00, 40),
            ('ART0007', 'Métronidazole 500mg', 4.50, 9.00, 60),
            ('ART0008', 'Ciprofloxacine 500mg', 8.00, 16.00, 30),
            ('ART0009', 'Diclofénac 50mg', 3.50, 7.00, 90),
            ('ART0010', 'Cotrimoxazole 480mg', 2.00, 4.00, 150),
            ('ART0011', 'Seringue 5ml', 0.20, 0.50, 500),
            ('ART0012', 'Gants latex (boîte)', 8.00, 15.00, 25),
            ('ART0013', 'Compresses stériles', 1.00, 2.00, 300),
            ('ART0014', 'Alcool 70%', 3.00, 5.00, 50),
            ('ART0015', 'Bétadine 125ml', 5.00, 10.00, 40),
        ]
        articles = []
        for code, designation, pa, pv, qte in articles_data:
            art, created = Farticle.objects.get_or_create(
                article=code,
                defaults={
                    'designation': designation,
                    'famille': random.choice(familles),
                    'classe': random.choice(classes),
                    'emballagee': emballages[0],
                    'emballageu': emballages[1],
                    'prix_achat': pa,
                    'prix_vente': pv,
                    'prix_vente_cdf': pv * 2800,
                    'quantitee': qte,
                    'LOCATION': location,
                    'user': user,
                    'sirccussal': sirccussal
                }
            )
            articles.append(art)
        self.stdout.write(f'  [OK] {len(articles)} articles créés')
        return articles

    def create_medecins(self, user, sirccussal):
        """Crée des médecins de test.

        Règle métier : l'utilisateur connecté (testuser) est lié à UN SEUL
        médecin (les vues font Medecin.objects.get(user_id=...)). Les autres
        médecins et les hôpitaux externes n'ont PAS de compte utilisateur
        (user=NULL), sinon le lookup par user_id lève MultipleObjectsReturned.
        """
        medecins_data = [
            # (nom, specialite, grade, fonction, statue, user_lie_a_l_utilisateur)
            ('Dr. Jean Mukendi', 'MEDICAL', 'Spécialiste', 'Médecin Chef', True, True),
            ('Dr. Marie Kabongo', 'MEDICAL', 'Généraliste', 'Médecin', True, False),
            ('Dr. Pierre Lumumba', 'MEDICAL', 'Chirurgien', 'Chef Service', True, False),
            ('Dr. Sophie Tshisekedi', 'MEDICAL', 'Pédiatre', 'Médecin', True, False),
            ('Hôpital Général de Kinshasa', 'HOPITAL', None, None, False, False),
            ('Clinique Ngaliema', 'HOPITAL', None, None, False, False),
            ('Centre Hospitalier Universitaire', 'HOPITAL', None, None, False, False),
        ]
        medecins = []
        for nom, specialite, grade, fonction, statue, is_current in medecins_data:
            med, created = Medecin.objects.get_or_create(
                Nom=nom,
                sirccussal=sirccussal if statue else None,
                defaults={
                    'Specialite': specialite,
                    'grade': grade,
                    'fonction': fonction,
                    'statue': statue,
                    # Seul le médecin courant possède un compte ; les hôpitaux
                    # externes restent user=NULL / sirccussal=NULL.
                    'user': user if is_current else None,
                }
            )
            medecins.append(med)
        self.stdout.write(f'  [OK] {len(medecins)} médecins créés')
        return medecins

    def create_patients(self, user, sirccussal):
        """Crée des patients de test"""
        patients_data = [
            ('KABILA Jean', 'M', '1985-03-15', 'C', '0812345678', '75kg'),
            ('MOBUTU Marie', 'F', '1990-07-22', 'M', '0823456789', '62kg'),
            ('LUMUMBA Pierre', 'M', '1978-11-30', 'C', '0834567890', '80kg'),
            ('KASAVUBU Anne', 'F', '1995-01-10', 'C', '0845678901', '55kg'),
            ('TSHOMBE Paul', 'M', '1982-06-05', 'M', '0856789012', '70kg'),
            ('KASA-VUBU Claire', 'F', '2000-09-18', 'C', '0867890123', '58kg'),
            ('MULELE Joseph', 'M', '1975-12-25', 'M', '0878901234', '85kg'),
            ('KIMBANGU Sarah', 'F', '1988-04-08', 'C', '0889012345', '60kg'),
            ('SENDWE André', 'M', '1992-08-14', 'C', '0890123456', '72kg'),
            ('ILUNGA Béatrice', 'F', '1998-02-28', 'C', '0801234567', '54kg'),
        ]
        patients = []
        for nom, sexe, date_nais, etat_civil, tel, poids in patients_data:
            pat, created = Patient.objects.get_or_create(
                nom=nom,
                sirccussal=sirccussal,
                defaults={
                    'sexe': sexe,
                    'date_nais': date_nais,
                    'etat_civil': etat_civil,
                    'telephone': tel,
                    'adresse': 'Kinshasa, RDC',
                    'user': user,
                }
            )
            patients.append(pat)
        self.stdout.write(f'  [OK] {len(patients)} patients créés')
        return patients

    def create_types_examens(self, user, sirccussal):
        """Crée des types d'examens"""
        types_data = [
            'Hématologie',
            'Biochimie',
            'Parasitologie',
            'Bactériologie',
            'Imagerie',
            'Sérologie',
        ]
        types = []
        for designation in types_data:
            type_ex, created = TypeExamen.objects.get_or_create(
                designation=designation,
                sirccussal=sirccussal,
                defaults={
                    'user': user,
                }
            )
            types.append(type_ex)
        self.stdout.write(f'  [OK] {len(types)} types d\'examens créés')
        return types

    def create_examens(self, user, sirccussal, types_examens):
        """Crée des examens de test"""
        examens_data = [
            ('EX001', 'Numération Formule Sanguine (NFS)', 0, 15.00, '4.5-11.0 x10^9/L'),
            ('EX002', 'Glycémie à jeun', 1, 10.00, '0.70-1.10 g/L'),
            ('EX003', 'Goutte épaisse (Paludisme)', 2, 8.00, 'Négatif'),
            ('EX004', 'ECBU', 3, 20.00, 'Stérile'),
            ('EX005', 'Radiographie thoracique', 4, 35.00, 'Normal'),
            ('EX006', 'Test VIH', 5, 15.00, 'Négatif'),
            ('EX007', 'Créatinine', 1, 12.00, '6-12 mg/L'),
            ('EX008', 'Transaminases (ASAT/ALAT)', 1, 18.00, '<40 UI/L'),
            ('EX009', 'Groupe sanguin + Rhésus', 0, 10.00, 'A/B/AB/O +/-'),
            ('EX010', 'Échographie abdominale', 4, 50.00, 'Normal'),
        ]
        examens = []
        for code, nom, type_idx, prix, val_normal in examens_data:
            ex, created = Examens.objects.get_or_create(
                code=code,
                sirccussal=sirccussal,
                defaults={
                    'examen': nom,
                    'type': types_examens[type_idx] if type_idx < len(types_examens) else None,
                    'prix': prix,
                    'val_normal': val_normal,
                    'statut': 'ordinaire',
                    'user': user,
                }
            )
            examens.append(ex)
        self.stdout.write(f'  [OK] {len(examens)} examens créés')
        return examens

    def create_consultations(self, user, sirccussal, patients, medecins):
        """Crée des consultations de test"""
        consultations = []
        medecins_internes = [m for m in medecins if m.statue]
        
        for i, patient in enumerate(patients):
            for j in range(random.randint(1, 3)):  # 1-3 consultations par patient
                date_consult = timezone.now() - timedelta(days=random.randint(0, 60))
                consult = Consultation.objects.create(
                    numeFiche=f'FICHE-{i+1:03d}-{j+1}',
                    patient=patient,
                    medecin=random.choice(medecins_internes),
                    temperature=f'{random.uniform(36.0, 39.0):.1f}°C',
                    tention=f'{random.randint(10, 14)}/{random.randint(6, 9)}',
                    poids=f'{random.randint(50, 90)}kg',
                    user=user,
                    sirccussal=sirccussal
                )
                consult.created_at = date_consult
                consult.save()
                consultations.append(consult)
        
        self.stdout.write(f'  [OK] {len(consultations)} consultations créées')
        return consultations

    def create_diagnostiques(self, user, sirccussal, patients, consultations):
        """Crée des diagnostiques de test"""
        diagnostics_textes = [
            'Paludisme simple',
            'Infection respiratoire aiguë',
            'Gastro-entérite',
            'Hypertension artérielle',
            'Diabète type 2',
            'Anémie',
            'Fièvre typhoïde',
            'Infection urinaire',
        ]
        # Décision : référence au référentiel (code), créée si absente
        decision_par_legende = {
            'Ambulant': 'NON_INTERNER',
            'Hospitalisé': 'INTERNER',
            'Transféré': 'TRANSFERER',
            'Libéré': 'LIBERER',
        }
        def decision_code():
            return decision_par_legende[random.choice(list(decision_par_legende.keys()))]

        diagnostiques = []
        for consult in consultations:
            code = decision_code()
            dec, _ = DecisionConsultation.objects.get_or_create(
                code=code,
                defaults={'designation': code, 'actif': True,
                          'exige_emplacement': code in ('INTERNER', 'EN_OBSERVATION')})
            diag = Diagnostique.objects.create(
                patient=consult.patient,
                consultation=consult,
                diagnostique=random.choice(diagnostics_textes),
                decision=dec,
                user=user,
                sirccussal=sirccussal
            )
            diagnostiques.append(diag)
        
        self.stdout.write(f'  [OK] {len(diagnostiques)} diagnostiques créés')
        return diagnostiques

    def create_examens_effectues(self, user, sirccussal, patients, examens, consultations):
        """Crée des examens effectués de test"""
        exams_effectues = []
        
        for i, consult in enumerate(consultations[:15]):  # 15 premières consultations
            nb_examens = random.randint(1, 3)
            selected_examens = random.sample(examens, min(nb_examens, len(examens)))
            
            for j, examen in enumerate(selected_examens):
                exam_eff = ExamEffectuez.objects.create(
                    code=f'EFF-{i+1:03d}-{j+1}',
                    patient=consult.patient,
                    examen=examen,
                    consultation=consult,
                    comment='Examen de routine',
                    user=user,
                    sirccussal=sirccussal
                )
                exams_effectues.append(exam_eff)
        
        self.stdout.write(f'  [OK] {len(exams_effectues)} examens effectués créés')
        return exams_effectues

    def create_resultats(self, user, sirccussal, patients, exams_effectues):
        """Crée des résultats de test"""
        resultats = []
        
        for i, exam_eff in enumerate(exams_effectues):
            resultat = ResultatPatient.objects.create(
                code=f'RES-{i+1:03d}',
                examEffect=exam_eff,
                patient=exam_eff.patient,
                resultat=f'Valeur: {random.uniform(0.5, 15.0):.2f}',
                interpretation='Dans les limites normales' if random.random() > 0.3 else 'Valeur anormale - à surveiller',
                user=user,
                sirccussal=sirccussal
            )
            resultats.append(resultat)
        
        self.stdout.write(f'  [OK] {len(resultats)} résultats créés')
        return resultats

    def create_transferts(self, user, sirccussal, consultations, medecins):
        """Crée des transferts de test"""
        transferts = []
        hopitaux = [m for m in medecins if not m.statue]
        
        # Quelques transferts
        for consult in consultations[:5]:
            transfert = Transfert.objects.create(
                consult=consult,
                medecin=random.choice(hopitaux) if hopitaux else random.choice(medecins),
                motif='Besoin de soins spécialisés',
                comment='Transfert pour prise en charge avancée',
                user=user,
                sirccussal=sirccussal
            )
            transferts.append(transfert)
        
        self.stdout.write(f'  [OK] {len(transferts)} transferts créés')
        return transferts

    def create_references(self, user, sirccussal, consultations, exams_effectues):
        """Crée des références pour la caisse"""
        references = []
        
        # Références pour consultations
        for i, consult in enumerate(consultations[:10]):
            ref = Reference.objects.create(
                libele_ref=f'REF-CONS-{i+1:03d}',
                nom_ref=f'Consultation {consult.patient.nom if consult.patient else "N/A"}',
                description_ref='Frais de consultation',
                consultation=consult,
                user=user,
                sirccussal=sirccussal
            )
            references.append(ref)
        
        # Références pour examens
        for i, exam in enumerate(exams_effectues[:10]):
            ref = Reference.objects.create(
                libele_ref=f'REF-EXAM-{i+1:03d}',
                nom_ref=f'Examen {exam.examen.examen if exam.examen else "N/A"}',
                description_ref='Frais d\'examen',
                examen=exam,
                user=user,
                sirccussal=sirccussal
            )
            references.append(ref)
        
        self.stdout.write(f'  [OK] {len(references)} références créées')
        return references

    def create_caisses(self, user, sirccussal, patients, references):
        """Crée des mouvements de caisse de test"""
        caisses = []
        taux = Decimal('2800.00')
        
        # Entrées de caisse (paiements)
        for i, ref in enumerate(references):
            montant = Decimal(str(random.randint(10, 100)))
            caisse = Caisse.objects.create(
                type_operation='ENTREE',
                reference=ref,
                libelle_consultation=f'Paiement {ref.libele_ref}',
                patient=random.choice(patients),
                montant_dollars=montant,
                taux_jour=taux,
                montant_francs=montant * taux,
                user=user,
                sirccussal=sirccussal
            )
            caisses.append(caisse)
        
        # Quelques sorties de caisse
        sorties_libelles = [
            'Achat fournitures médicales',
            'Paiement fournisseur',
            'Frais de maintenance',
            'Achat médicaments',
            'Frais divers',
        ]
        
        for i in range(5):
            montant = Decimal(str(random.randint(50, 200)))
            caisse = Caisse.objects.create(
                type_operation='SORTIE',
                libelle_consultation=random.choice(sorties_libelles),
                montant_dollars=montant,
                taux_jour=taux,
                montant_francs=montant * taux,
                user=user,
                sirccussal=sirccussal
            )
            caisses.append(caisse)
        
        self.stdout.write(f'  [OK] {len(caisses)} mouvements de caisse créés')
        return caisses
