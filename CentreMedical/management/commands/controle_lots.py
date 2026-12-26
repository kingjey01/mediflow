# -*- coding: utf-8 -*-
"""CONTRÔLE DE COHÉRENCE des lots (tâche 147).

Compare, pour chaque produit et conditionnement, le stock global calculé par
les mouvements de la PHARMACIE avec la somme des quantités disponibles des
lots. Une divergence signale un circuit de sortie qui n'est pas passé par le
mécanisme central FEFO, ou une donnée historique non reprise.

    python manage.py controle_lots
    python manage.py controle_lots --agence 12 --strict

`--strict` transforme la présence d'un écart en code de sortie 1, utilisable
dans un contrôle automatisé. Le contrôle ne modifie AUCUNE donnée.
"""
from django.core.management.base import BaseCommand

from CentreMedical.stock_lots import ecarts_lots


class Command(BaseCommand):
    help = "Vérifie que le stock global de la pharmacie égale la somme des lots."

    def add_arguments(self, parser):
        parser.add_argument('--agence', type=int, default=None,
                            help="Limiter à une succursale (identifiant).")
        parser.add_argument('--strict', action='store_true',
                            help="Code de sortie 1 si un écart est trouvé.")

    def handle(self, *args, **options):
        ecarts = ecarts_lots(agence_id=options.get('agence'))
        if not ecarts:
            self.stdout.write(self.style.SUCCESS(
                "Cohérence vérifiée : stock global = somme des lots."))
            return
        self.stdout.write(self.style.WARNING(
            "%d produit(s) en écart :" % len(ecarts)))
        for ecart in ecarts:
            self.stdout.write(
                "  %s / %s : global %.2f, lots %.2f (écart %+.2f)"
                % (ecart['article'], ecart['emballage'] or '—',
                   ecart['global'], ecart['lots'], ecart['ecart']))
        if options.get('strict'):
            raise SystemExit(1)
