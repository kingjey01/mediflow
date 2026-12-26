# -*- coding: utf-8 -*-
"""
Commande Django : accorde au poste PHARMACIE les permissions de ses écrans.

Usage :
    python manage.py seed_permission_pharmacie

Permissions accordées (codename `gestionstock.*`) :
  * `Produit`               — référentiel des produits (suppression, doublon) ;
  * `Bon_Commande_Externe`  — écran « Commande Produit » ;
  * `Entrer_Stock`          — écran « Entrer Stock Par Commande ».

Pourquoi c'est nécessaire
-------------------------
L'écran de création de produit (`centremedical:createproduit`, template
`produit.html`) enregistre via une vue ouverte à tout utilisateur connecté,
mais sa SUPPRESSION et son CONTRÔLE DE DOUBLON passent par
`gestionstock:produit`, protégée par
`@permission_required('gestionstock.Produit', raise_exception=True)`.
Les écrans de commande et d'entrée en stock sont protégés de la même façon.
Ces permissions existent en base mais n'étaient détenues par personne : hors
superutilisateur, tout pharmacien recevait un 403 après avoir cliqué sur les
entrées de son propre menu.

TÂCHE 125 : la liste couvre désormais les TROIS écrans du menu Pharmacie. La
permission reste nominative (rattachée au compte), jamais déduite d'un groupe :
elle s'accorde et se retire fiche par fiche.

Idempotente : relançable sans effet (n'ajoute que ce qui manque).
"""
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType

from django.core.management.base import BaseCommand

from gestionstock.models import Farticle
from parametrage.models import CustomUser

CODES = ('Produit', 'Bon_Commande_Externe', 'Entrer_Stock')

# Libellés lisibles, pour une permission qui devrait être créée.
LIBELLES = {
    'Produit': 'Onglet Produit',
    'Bon_Commande_Externe': 'Commande produit',
    'Entrer_Stock': 'Entrée en stock',
}


class Command(BaseCommand):
    help = ("Accorde les permissions des écrans Pharmacie aux utilisateurs "
            "du service PHARMACIE.")

    def _permission(self, codename):
        """La permission `gestionstock.<codename>`, créée si elle manque.

        On la cherche PAR CODENAME d'abord : les permissions du projet portent
        parfois un autre type de contenu que `Farticle` (commande, mouvements).
        Créer aveuglément sur `Farticle` aurait produit un doublon que
        `has_perm('gestionstock.X')` aurait certes reconnu, mais qui aurait
        brouillé l'administration.
        """
        perm = Permission.objects.filter(
            codename=codename, content_type__app_label='gestionstock').first()
        if perm is not None:
            return perm, False
        ct = ContentType.objects.get_for_model(Farticle)
        perm = Permission.objects.create(
            codename=codename, content_type=ct,
            name=LIBELLES.get(codename, codename))
        return perm, True

    def handle(self, *args, **options):
        permissions = []
        for codename in CODES:
            perm, creee = self._permission(codename)
            permissions.append(perm)
            self.stdout.write(self.style.SUCCESS(
                f'Permission gestionstock.{codename} '
                f'{"créée" if creee else "déjà présente"}.'
            ))

        users = CustomUser.objects.filter(
            affectation__location='PHARMACIE').distinct().order_by('username')
        if not users.exists():
            self.stdout.write(self.style.WARNING(
                "Aucun utilisateur ne porte le service PHARMACIE : rien à faire."
            ))
            return

        mises_a_jour = 0
        for u in users:
            manquantes = [p for p in permissions
                          if not u.has_perm(f'{p.content_type.app_label}.{p.codename}')]
            if manquantes:
                u.user_permissions.add(*manquantes)
                mises_a_jour += 1
                self.stdout.write('  + %s : %s' % (
                    u.username,
                    ', '.join(p.codename for p in manquantes)))

        self.stdout.write(self.style.SUCCESS(
            f'{mises_a_jour} utilisateur(s) mis à jour sur {users.count()} '
            'portant le service PHARMACIE.'
        ))
        self.stdout.write(
            "Rappel : les superutilisateurs ont déjà toutes les permissions, "
            "ils n'apparaissent pas dans ce décompte."
        )
