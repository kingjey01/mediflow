# -*- coding: utf-8 -*-
"""
Commande Django : ajoute des données de test pour le module EXAMEN.

Usage :
    python manage.py seed_examens

Ce que cela crée (sans doublon, idempotent) :
  1. Enrichit le catalogue : TypeExamen + Examens si absents.
  2. Crée des patients + consultations pour le MÉDECIN lié au compte
     (les vues font `Medecin.objects.get(user_id=...)`), afin que la page
     d'examens du médecin (prescription) propose des patients.
  3. Pour une partie de ces consultations : des prescriptions d'examens
     (ExamEffectuez) SANS résultat -> visibles au laboratoire.
  4. Pour les autres : aucune prescription -> disponibles dans le
     sélecteur de patient de la page d'examen.
"""

from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model

from parametrage.models import Sirccussal, CustomUser
from CentreMedical.models import (
    Patient, Medecin, Consultation,
    TypeExamen, Examens, ExamEffectuez,
)

# --- Données catalogue supplémentaires (ajoutées seulement si absentes) ---
TYPE_EXAMENS_SUP = ['Microbiologie', 'Immunologie']
EXAMENS_SUP = [
    # (type, nom, statut, prix, val_normal)
    ('Microbiologie', 'Coproculture', 'ordinaire', 25.0, 'Flore normale'),
    ('Microbiologie', 'Uroculture avec antibiogramme', 'ordinaire', 40.0, 'Négative'),
    ('Immunologie', 'Sérologie VIH', 'special', 15.0, 'Négatif'),
    ('Immunologie', 'Test de grossesse (β-hCG)', 'special', 10.0, 'Négatif'),
]

# --- Nouveaux patients + consultations pour le médecin connecté ---
# (nom, sexe, date_nais, etat_civil, telephone, poids)
NOUVEAUX_PATIENTS = [
    ('MWAMBA Christelle', 'F', '1993-05-12', 'C', '+243901234501', '58kg'),
    ('KALALA Didier', 'M', '1986-11-03', 'M', '+243901234502', '74kg'),
    ('BOSOMBO Esther', 'F', '2001-08-25', 'C', '+243901234503', '60kg'),
    ('NGANDU Fiston', 'M', '1979-02-14', 'M', '+243901234504', '82kg'),
    ('ILUNGA Grace', 'F', '1996-12-07', 'C', '+243901234505', '63kg'),
    ('KABEYA Hervé', 'M', '1990-09-19', 'C', '+243901234506', '70kg'),
]

# Indices des patients (dans NOUVEAUX_PATIENTS) qui reçoivent une
# prescription d'examen (les autres restent disponibles pour prescrire).
PRESCRITS = [0, 2, 4]


class Command(BaseCommand):
    help = 'Ajoute des données de test pour le module Examen (prescription + labo).'

    def handle(self, *args, **options):
        sirccussal = Sirccussal.objects.first()
        if not sirccussal:
            self.stdout.write(self.style.ERROR('Aucun Sirccussal en base. Lancez d\'abord `python manage.py seed`.'))
            return

        user = CustomUser.objects.exclude(is_superuser=True).first()
        if not user:
            user = CustomUser.objects.first()
        if not user:
            self.stdout.write(self.style.ERROR('Aucun utilisateur. Créez-en un avant de lancer seed_examens.'))
            return

        # Le médecin lié au compte connecté (les vues l'identifient ainsi)
        medecin = Medecin.objects.filter(user_id=user.id).first()
        if not medecin:
            self.stdout.write(self.style.ERROR(
                'Aucun médecin lié au compte %s. Le seed doit relier un médecin au compte (voir seed.py).' % user.username))
            return

        self.stdout.write(self.style.WARNING('=== SEED_EXAMENS ==='))

        # Poids par patient (pour alimenter les signes vitaux des consultations)
        self._poids = {nom: poids for (nom, _s, _d, _ec, _t, poids) in NOUVEAUX_PATIENTS}

        # 1) Catalogue
        n_t, n_e = self._enrichir_catalogue(sirccussal, user)

        # 2) Patients + consultations
        patients = self._creer_patients(sirccussal, user)
        consultes = self._creer_consultations(patients, medecin, user, sirccussal)

        # 3) Prescriptions pour certains patients consultés
        n_presc = self._creer_prescriptions(consultes, medecin, user, sirccussal, PRESCRITS)

        dispo = sum(1 for i, p in enumerate(patients) if i not in PRESCRITS)

        self.stdout.write(self.style.SUCCESS(
            'Terminé : +%d types, +%d examens, %d patients, %d consultations, '
            '%d prescriptions en attente, %d patients restent disponibles pour prescrire.'
            % (n_t, n_e, len(patients), len(consultes), n_presc, dispo)
        ))

    # ------------------------------------------------------------------
    def _enrichir_catalogue(self, sirccussal, user):
        n_t = n_e = 0
        types = {}
        for lib in TYPE_EXAMENS_SUP:
            t, created = TypeExamen.objects.get_or_create(
                designation=lib,
                sirccussal=sirccussal,
                defaults={'user': user},
            )
            types[lib] = t
            if created:
                n_t += 1

        for type_lib, nom, statut, prix, val_normal in EXAMENS_SUP:
            t = types.get(type_lib)
            ex, created = Examens.objects.get_or_create(
                examen=nom,
                sirccussal=sirccussal,
                defaults={
                    'type': t,
                    'statut': statut,
                    'prix': prix,
                    'val_normal': val_normal,
                    'comment': 'Examen de test',
                    'user': user,
                },
            )
            if created:
                n_e += 1
        self.stdout.write(f'  [OK] Catalogue : +{n_t} type(s), +{n_e} examen(s)')
        return n_t, n_e

    def _creer_patients(self, sirccussal, user):
        patients = []
        for nom, sexe, date_nais, etat_civil, tel, poids in NOUVEAUX_PATIENTS:
            p, created = Patient.objects.get_or_create(
                nom=nom,
                sirccussal=sirccussal,
                defaults={
                    'sexe': sexe,
                    'date_nais': date_nais,
                    'etat_civil': etat_civil,
                    'telephone': tel,
                    'taille': '',
                    'statut': 'EXTERNE',
                    'adresse': 'Kinshasa, RDC',
                    'user': user,
                },
            )
            patients.append(p)
        self.stdout.write(f'  [OK] {len(patients)} patients présents (nouveaux si absents)')
        return patients

    def _creer_consultations(self, patients, medecin, user, sirccussal):
        consultes = []
        for i, p in enumerate(patients):
            if Consultation.objects.filter(patient=p, medecin=medecin).exists():
                consultes.append(Consultation.objects.filter(patient=p, medecin=medecin).first())
                continue
            c = Consultation.objects.create(
                patient=p,
                medecin=medecin,
                numeFiche=f'CMBB/{p.id}',
                temperature='36.9',
                tention='12/8',
                poids=self._poids.get(p.nom, ''),
                user=user,
                sirccussal=sirccussal,
            )
            consultes.append(c)
        self.stdout.write(f'  [OK] {len(consultes)} consultations pour Dr {medecin.Nom}')
        return consultes

    def _creer_prescriptions(self, consultes, medecin, user, sirccussal, indices):
        """Crée une prescription (groupe de ExamEffectuez) pour certains patients."""
        catalogue = list(Examens.objects.for_user_sirccussal(user))
        n = 0
        for pos, idx in enumerate(indices):
            if idx >= len(consultes):
                continue
            consult = consultes[idx]
            # Déjà prescrit par cet utilisateur pour ce patient -> on saute
            if ExamEffectuez.objects.filter(patient=consult.patient, user=user).exists():
                continue
            # Prend 2 examens distincts du catalogue
            picked = catalogue[(pos * 2) % len(catalogue):][:2]
            if len(picked) < 2 and len(catalogue) >= 2:
                picked = [catalogue[pos % len(catalogue)], catalogue[(pos + 1) % len(catalogue)]]
            code = f'PEX-{pos + 1:03d}'
            for ex in picked:
                ExamEffectuez.objects.create(
                    code=code,
                    patient=consult.patient,
                    examen=ex,
                    consultation=consult,
                    comment='Examen de routine',
                    user=user,
                    sirccussal=sirccussal,
                )
                n += 1
        self.stdout.write(f'  [OK] {n} ExamEffectuez créés (en attente de résultat)')
        return n
