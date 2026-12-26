# -*- coding: utf-8 -*-
"""Jeu de données de démonstration/idempotent pour Mediflow.

Couvre les postes Réception, Triage, Médecin, Infirmier/PEC, Pharmacie,
Laboratoire, Imagerie, Caisse et Administration.
"""
from datetime import date, timedelta
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from gestionstock.models import Farticle, Femballage, Ffamilles, Fclasse
from parametrage.models import CustomUser, Flocation
from CentreMedical.models import (
    CategorieMalade, Consultation, EtapeConsultation, ExamEffectuez, Examens,
    Facture, Medecin, MotifPassage, Passage, Patient, Paiement, PriseEnCharge,
    RegleTarifaire, ResultatPatient, RendezVous, ServiceSoin, TypeExamen,
)
from CentreMedical.facturation import creer_facture_venue, enregistrer_paiement


class Command(BaseCommand):
    help = "Crée un jeu de données Mediflow couvrant tous les postes (idempotent)."

    @transaction.atomic
    def handle(self, *args, **options):
        surcu = __import__('parametrage.models', fromlist=['Sirccussal']).Sirccussal.objects.first()
        if surcu is None:
            self.stderr.write('Aucune succursale : lancez d’abord les fixtures de base.')
            return
        # Postes et utilisateurs de démonstration.
        postes = {
            'RECEPTION': 'demo_reception', 'AFFECTATION': 'demo_triage',
            'MEDECIN': 'demo_medecin', 'INFIRMIER': 'demo_infirmier',
            'PHARMACIE': 'demo_pharmacie', 'LABORATOIRE': 'demo_laboratoire',
            'IMAGERIE': 'demo_imagerie', 'AFFECTATION_IMAGERIE': 'demo_imagerie',
            'SPECIALISTE': 'demo_specialiste', 'CAISSE': 'demo_caisse',
            'FACTURATION': 'demo_facturation',
        }
        users = {}
        for code, username in postes.items():
            loc = Flocation.objects.filter(location=code).first()
            if loc is None:
                loc = Flocation.objects.create(location=code, designation=code,
                                               codesocie=getattr(surcu, 'societe_id', None))
            u, created = CustomUser.objects.get_or_create(
                username=username,
                defaults={'first_name': username.replace('demo_', '').title(),
                          'email': '%s@mediflow.local' % username,
                          'surcu': surcu})
            if created:
                u.set_password('Mediflow2026!')
                u.sexe = 'M'
                u.save()
            u.affectation.add(loc)
            users[code] = u
        chirurgien = users.get('MEDECIN')
        med, _ = Medecin.objects.get_or_create(
            user=chirurgien, defaults={'Nom': 'Dr démo Médecin', 'Specialite': 'MEDICAL',
                                       'statue': True, 'sirccussal': surcu})
        specialiste = users.get('SPECIALISTE')
        if specialiste:
            Medecin.objects.get_or_create(
                user=specialiste,
                defaults={'Nom': 'Dr démo Spécialiste', 'Specialite': 'MEDICAL',
                          'statue': True, 'sirccussal': surcu})
        # Référentiels de soins.
        services = {}
        for code, nom in [('CONSULTATION', 'Consultation générale'),
                          ('LABORATOIRE', 'Laboratoire'),
                          ('IMAGERIE', 'Imagerie médicale'),
                          ('PHARMACIE', 'Pharmacie'),
                          ('URGENCES', 'Urgences')]:
            services[code], _ = ServiceSoin.objects.get_or_create(
                code=code, defaults={'designation': nom, 'actif': True, 'sirccussal': surcu,
                                     'user': users.get('MEDECIN')})
        motifs = {}
        for code, nom in [('CONSULTATION', 'Consultation'),
                          ('CONTROLE', 'Contrôle'),
                          ('URGENCE', 'Urgence'),
                          ('PRELEVEMENT', 'Prélèvement')]:
            motifs[code], _ = MotifPassage.objects.get_or_create(
                code=code, defaults={'designation': nom, 'actif': True, 'sirccussal': surcu,
                                     'user': users.get('MEDECIN')})
        cats = {}
        for code, nom in [('PRIVE', 'Privé'), ('ENTREPRISE', 'Entreprise'), ('EXTERNE', 'Externe')]:
            cats[code], _ = CategorieMalade.objects.get_or_create(
                designation=nom, sirccussal=surcu, defaults={'statut': code if code in ('ENTREPRISE', 'EXTERNE') else 'PRIVE', 'actif': True, 'user': users.get('MEDECIN')})
        # Examens laboratoire et imagerie.
        types = {}
        for fam, nom in [('LABORATOIRE', 'Hématologie'), ('LABORATOIRE', 'Biochimie'),
                         ('IMAGERIE', 'Radiologie'), ('IMAGERIE', 'Échographie')]:
            types[(fam, nom)], _ = TypeExamen.objects.get_or_create(
                designation=nom, famille=fam, sirccussal=surcu,
                defaults={'prix': 15 if fam == 'LABORATOIRE' else 35, 'user': users.get('MEDECIN')})
        exams = {}
        for code, nom, fam, typ, prix in [
                ('DEMO-NFS', 'NFS', 'LABORATOIRE', 'Hématologie', 15),
                ('DEMO-GLY', 'Glycémie', 'LABORATOIRE', 'Biochimie', 10),
                ('DEMO-RX', 'Radiographie thorax', 'IMAGERIE', 'Radiologie', 35),
                ('DEMO-ECHO', 'Échographie abdominale', 'IMAGERIE', 'Échographie', 45)]:
            exams[code], _ = Examens.objects.get_or_create(
                code=code, defaults={'examen': nom, 'famille': fam, 'type': types[(fam, typ)],
                                     'prix': prix, 'devise': 'USD', 'sirccussal': surcu,
                                     'user': users.get('MEDECIN')})
        # Règles tarifaires par service/motif.
        for svc_code, usd, cdf in [('CONSULTATION', 20, 60000), ('LABORATOIRE', 15, 45000),
                                    ('IMAGERIE', 35, 105000), ('URGENCES', 30, 90000)]:
            RegleTarifaire.objects.get_or_create(
                service=services[svc_code], motif=motifs.get('CONSULTATION' if svc_code != 'URGENCES' else 'URGENCE'),
                sirccussal=surcu, defaults={'type_regle': 'FACTURABLE', 'montant_usd': usd,
                                            'montant_cdf': cdf, 'devise': 'USD', 'actif': True,
                                            'libelle': 'Tarif ' + svc_code, 'user': users.get('MEDECIN')})
        # Patients et venues.
        patients = []
        for i, (nom, cat) in enumerate([('DEMO Kabila', 'PRIVE'), ('DEMO Sarah', 'ENTREPRISE'),
                                        ('DEMO Emmanuel', 'EXTERNE'), ('DEMO Grace', 'PRIVE'),
                                        ('DEMO Patient Suivi', 'ENTREPRISE')], start=1):
            p, _ = Patient.objects.get_or_create(
                nom=nom, sirccussal=surcu,
                defaults={'email': 'DEMO/%s/%03d' % (surcu.id if surcu else 1, i),
                          'sexe': 'M' if i % 2 else 'F', 'telephone': '+243 000 000 %03d' % i,
                          'categorie_malade': cats[cat], 'user': users.get('RECEPTION')})
            patients.append(p)
        venues = []
        for i, p in enumerate(patients):
            svc = services['CONSULTATION' if i < 3 else ('LABORATOIRE' if i == 3 else 'IMAGERIE')]
            mot = motifs['CONSULTATION' if i < 3 else 'PRELEVEMENT']
            c, _ = Consultation.objects.get_or_create(
                patient=p, service_soin=svc, numeFiche=p.email,
                defaults={'medecin': med, 'statut': 'EN_COURS', 'sirccussal': surcu,
                          'user': users.get('MEDECIN')})
            pas, created = Passage.objects.get_or_create(
                consultation=c, patient=p, motif=mot, date_arrivee=date.today() - timedelta(days=i),
                defaults={'service_soin': svc, 'service_destination': svc, 'medecin': med,
                          'statut_venue': 'ARRIVEE', 'type_venue': 'CONSULTATION',
                          'user': users.get('RECEPTION'), 'sirccussal': surcu,
                          'temperature': '37.0', 'poids': '65'})
            if created:
                creer_facture_venue(pas, user=users.get('RECEPTION'))
            venues.append(pas)
        # Paiements partiels et total pour la caisse.
        for f in Facture.objects.filter(passage__in=venues)[:3]:
            if not f.paiements.exists() and f.total_usd > 0:
                enregistrer_paiement(f, montant_usd=min(10, f.reste_usd), user=users.get('PHARMACIE'))
        # Examens et résultats pour laboratoire/imagerie.
        for idx, code in enumerate(('DEMO-NFS', 'DEMO-GLY', 'DEMO-RX', 'DEMO-ECHO')):
            ex = exams[code]
            p = patients[idx % len(patients)]
            c = Consultation.objects.filter(patient=p).first()
            if c is None:
                continue
            eff, created = ExamEffectuez.objects.get_or_create(
                code='DEMO-%s-%s' % (code, p.id), patient=p, examen=ex, consultation=c,
                defaults={'statut': 'REALISE', 'etablissement': 'INTERNE', 'origine': 'INTERNE',
                          'date_validation': timezone.now(), 'user': users.get('MEDECIN'),
                          'sirccussal': surcu, 'prix_applique': ex.prix,
                          'specialiste': None})
            if created:
                ResultatPatient.objects.create(code=eff.code, examEffect=eff, patient=p,
                                               resultat='Résultat de démonstration — ' + code,
                                               interpretation='Interprétation de démonstration',
                                               user=users.get('LABORATOIRE'), sirccussal=surcu)
        # Rendez-vous de démonstration.
        RendezVous.objects.get_or_create(
            patient=patients[0], medecin=med, date_rdv=date.today() + timedelta(days=1),
            defaults={'motif': 'Rendez-vous de démonstration', 'statut': 'PLANIFIE',
                      'sirccussal': surcu, 'user': users.get('RECEPTION')})
        self.stdout.write(self.style.SUCCESS(
            'Seed Mediflow terminé : %s patients, %s services, %s factures.' % (
                Patient.objects.filter(nom__startswith='DEMO ').count(),
                ServiceSoin.objects.count(), Facture.objects.count())))
