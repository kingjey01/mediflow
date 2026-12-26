# -*- coding: utf-8 -*-
"""Clôture les consultations ouvertes depuis plus de 5 jours sans prise en charge.

Usage :
    python manage.py cloturer_consultations_anciennes

La même règle tourne déjà de façon opportuniste via le signal `request_started`
(`CentreMedical/signaux.py`). Cette commande offre le chemin PLANIFIÉ strict :
un cron (ou un planificateur système) l'appelle à intervalle régulier, et elle
réutilise exactement la même fonction — aucune seconde règle métier.

Idempotente : relancer la commande ne reclôture pas une consultation déjà
fermée et ne réécrit pas sa date de clôture.
"""
from django.core.management.base import BaseCommand

from CentreMedical.signaux import fermer_consultations_sans_prise_en_charge


class Command(BaseCommand):
    help = ("Clôture les consultations ouvertes depuis plus de 5 jours sans "
            "diagnostic, prescription, examen, étape médicale ou soin infirmier.")

    def handle(self, *args, **options):
        fermees = fermer_consultations_sans_prise_en_charge()
        self.stdout.write(self.style.SUCCESS(
            "%d consultation(s) clôturée(s) automatiquement%s."
            % (len(fermees),
               (" : " + ", ".join(str(i) for i in fermees)) if fermees else "")))
