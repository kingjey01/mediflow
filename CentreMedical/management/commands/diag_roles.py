# -*- coding: utf-8 -*-
"""
DIAGNOSTIC — barre latérale / onglets vides après connexion.

À exécuter SUR LE SERVEUR DE PRODUCTION, dans le venv, à la racine du projet :

    python manage.py diag_roles                 # tous les comptes staff
    python manage.py diag_roles --user admin    # un compte précis (répétable)
    python manage.py diag_roles --user admin --no-render   # lecture seule

La commande suit l'ordre exact dans lequel Django résout l'affichage des onglets
et affiche, pour chaque maillon, la valeur RÉELLEMENT présente sur le serveur :

  1. le context processor `stock.contexts.user_roles` est-il déclaré et importable ?
  2. les affectations (FLOCATION) que le compte possède réellement en base ;
  3. les rôles qui en sont déduits (intersection avec ROLE_CODES) ;
  4. quel fichier `main.html` Django charge vraiment, et quelle version ;
  5. le rendu HTTP réel de la page d'accueil avec ce compte.

Le point 5 utilise `force_login` : il ne remplit PAS les clés de session
`locationuser` / `idlocationuser` (seul `check()` le fait). Si les onglets
apparaissent au point 5, le problème est donc dans `check()` (connexion), pas
dans les rôles ; s'ils n'apparaissent pas, il est dans les points 1 à 4.
"""
import importlib
import traceback

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.urls import reverse

from parametrage.models import Flocation

OK = '  [OK]   '
KO = '  [KO]   '
INFO = '  [..]   '
MAX_LOC = 40


class Command(BaseCommand):
    help = "Diagnostique l'affichage des onglets du dashboard (rôles / affectations)."

    def add_arguments(self, parser):
        parser.add_argument('--user', action='append', default=None,
                            help="Nom d'utilisateur à tester (répétable). Défaut : tous les staff.")
        parser.add_argument('--no-render', action='store_true',
                            help='Sauter le rendu HTTP (aucune écriture en base).')

    def handle(self, *args, **options):
        self.problemes = []
        self._titre('1/5 — CONTEXT PROCESSOR DES RÔLES')
        self._context_processor()
        self._titre('2/5 — TEMPLATE main.html RÉELLEMENT CHARGÉ')
        self._template()
        self._titre('3/5 — AFFECTATIONS EN BASE')
        users = self._comptes(options['user'])
        self._affectations(users)
        self._titre('4/5 — POSTES DISPONIBLES À LA CONNEXION')
        self._postes()
        if options['no_render']:
            self._titre('5/5 — RENDU HTTP (sauté : --no-render)')
        else:
            self._titre("5/5 — RENDU HTTP RÉEL DE LA PAGE D'ACCUEIL")
            self._rendu(users)
        self._conclusion()

    # ------------------------------------------------------------------
    def _titre(self, texte):
        self.stdout.write(self.style.MIGRATE_HEADING('\n=== %s ===' % texte))

    def _context_processor(self):
        processeurs = []
        for cfg in settings.TEMPLATES:
            processeurs += list(cfg.get('OPTIONS', {}).get('context_processors', []))

        if 'stock.contexts.user_roles' in processeurs:
            self.stdout.write(OK + "`stock.contexts.user_roles` est déclaré dans settings.TEMPLATES")
        else:
            self._problème("`stock.contexts.user_roles` ABSENT de settings.TEMPLATES")
            self.stdout.write(self.style.ERROR(
                KO + "`stock.contexts.user_roles` ABSENT de settings.TEMPLATES\n"
                "         -> `user_roles` vaut None dans TOUS les templates : aucun onglet ne sort.\n"
                "         -> cause : le stock/settings.py du serveur est l'ancienne version (non uploadé)."))
            self.stdout.write(INFO + 'Processeurs réellement déclarés :')
            for p in processeurs:
                self.stdout.write('           - %s' % p)

        try:
            mod = importlib.import_module('stock.contexts')
            self.stdout.write(OK + 'stock/contexts.py importable -> %s' % getattr(mod, '__file__', '?'))
            codes = getattr(mod, 'ROLE_CODES', None)
            if codes is None:
                self._problème('ROLE_CODES introuvable dans stock/contexts.py')
                self.stdout.write(self.style.ERROR(KO + 'ROLE_CODES introuvable dans stock/contexts.py'))
            else:
                self.stdout.write(INFO + 'ROLE_CODES = %s' % sorted(codes))
        except Exception as e:
            self._problème('stock/contexts.py non importable : %r' % e)
            self.stdout.write(self.style.ERROR(
                KO + 'stock/contexts.py NON importable : %r\n'
                "         -> ce fichier n'est pas suivi par git : vérifiez qu'il est bien sur le serveur." % e))

    def _template(self):
        from django.template.loader import get_template
        try:
            t = get_template('main.html')
        except Exception as e:
            self._problème('main.html introuvable : %r' % e)
            self.stdout.write(self.style.ERROR(KO + 'main.html introuvable : %r' % e))
            return

        origine = getattr(t, 'origin', None) or getattr(getattr(t, 'template', None), 'origin', None)
        chemin = getattr(origine, 'name', None) or '?'
        self.stdout.write(INFO + 'Fichier  : %s' % chemin)
        self.stdout.write(INFO + 'DIRS     : %s' % (settings.TEMPLATES[0].get('DIRS'),))

        try:
            with open(chemin, encoding='utf-8', errors='replace') as f:
                contenu = f.read()
        except Exception:
            contenu = ''
        self.stdout.write(INFO + 'Taille   : %d octets' % len(contenu))

        if 'session_module' in contenu:
            self.stdout.write(OK + 'menus pilotés par la SESSION ACTIVE (`session_module`) : version à jour')
        elif 'user_roles' in contenu:
            self.stdout.write(self.style.ERROR(
                KO + 'main.html du serveur = version INTERMÉDIAIRE.\n'
                '         Les menus dépendent encore de `user_roles` (UNION de tous les rôles)\n'
                "         et non de la session active -> l'étape 4 n'est pas déployée."))
            self._problème('%s : menus encore basés sur user_roles' % chemin)
        elif 'request.session.locationuser' in contenu:
            self._problème('main.html du serveur = ANCIENNE version (session.locationuser)')
            self.stdout.write(self.style.ERROR(
                KO + 'main.html du serveur = ANCIENNE version.\n'
                "         Il teste `request.session.locationuser`, c'est-à-dire la DÉSIGNATION du\n"
                "         poste choisie à la connexion, et non le code du poste.\n"
                '         -> le templates/main.html n\'a pas été uploadé.'))
        else:
            self.stdout.write(self.style.WARNING('  [?]   aucun marqueur de version reconnu dans ce fichier.'))

    def _comptes(self, noms):
        User = get_user_model()
        qs = User.objects.all().order_by('username')
        if noms:
            qs = qs.filter(username__in=noms)
            manquants = set(noms) - set(qs.values_list('username', flat=True))
            for m in sorted(manquants):
                self.stdout.write(self.style.WARNING('  [!]   compte introuvable : %s' % m))
        else:
            qs = qs.filter(is_staff=True)
        return list(qs)

    def _affectations(self, users):
        if not users:
            self.stdout.write(self.style.WARNING('  [!]   aucun compte à tester'))
            return
        for u in users:
            affs = list(u.affectation.all().order_by('location'))
            roles = sorted({a.location for a in affs if a.location in self._role_codes()})
            self.stdout.write('\n  --- %s (superuser=%s, actif=%s) ---' % (u.username, u.is_superuser, u.is_active))
            self.stdout.write(INFO + 'succursale (surcu) : %s' % (u.surcu or 'AUCUNE'))
            if not affs:
                self.stdout.write(self.style.ERROR(KO + 'AUCUNE affectation -> `user_roles` vide -> aucun onglet.'))
                self._problème('%s : aucune affectation' % u.username)
            for a in affs:
                marque = 'OK ' if a.location in self._role_codes() else 'HORS ROLE_CODES'
                self.stdout.write('           - %-20s | designation=%-25r | %s' % (a.location, a.designation, marque))
            if roles:
                self.stdout.write(OK + 'user_roles calculés = %s' % roles)
            elif affs:
                self.stdout.write(self.style.ERROR(
                    KO + 'user_roles = [] : aucune affectation ne correspond à ROLE_CODES %s'
                    % sorted(self._role_codes())))
                self._problème('%s : affectations hors ROLE_CODES' % u.username)

    def _postes(self):
        try:
            flocs = list(Flocation.objects.exclude(typelocation__in=['A', 'E']).order_by('designation'))
        except Exception as e:
            self.stdout.write(self.style.ERROR(KO + 'lecture de FLOCATION impossible : %r' % e))
            return
        self.stdout.write(INFO + '%d entrées dans la liste déroulante « poste » de la connexion' % len(flocs))
        for f in flocs[:MAX_LOC]:
            self.stdout.write('           - location=%-20r designation=%r' % (f.location, f.designation))
        if len(flocs) > MAX_LOC:
            self.stdout.write('           ... (%d de plus)' % (len(flocs) - MAX_LOC))
        self.stdout.write(INFO + "Rappel : `check()` connecte l'utilisateur SEULEMENT si le poste ET la succursale\n"
                                 "           choisis correspondent à ses affectations — sinon échec SILENCIEUX.")

    def _rendu(self, users):
        from django.test import Client
        from stock.contexts import (CLE_POSTE, CLE_POSTE_LIB,
                                    CLE_SUCCURSALE, CLE_SUCCURSALE_LIB)
        url = reverse('gestionstock:home')
        for u in users:
            c = Client()
            try:
                c.force_login(u)
                # force_login ne pose PAS la session active (seul check() le fait).
                # Comme le menu dépend désormais de la session active, on la
                # simule ici pour reproduire ce que voit réellement l'utilisateur.
                poste = (u.affectation.filter(location__in=sorted(self._role_codes()))
                         .order_by('location').first())
                s = c.session
                if poste is not None:
                    s[CLE_POSTE] = poste.location
                    s[CLE_POSTE_LIB] = poste.designation
                if u.surcu:
                    s[CLE_SUCCURSALE] = u.surcu.id
                    s[CLE_SUCCURSALE_LIB] = u.surcu.designation
                s.save()
                self.stdout.write(INFO + 'session active simulée : %s'
                                  % (poste.location if poste else 'AUCUNE'))
                resp = c.get(url)
                html = resp.content.decode('utf-8', errors='replace')
            except Exception:
                self._problème('%s : erreur au rendu de la page' % u.username)
                self.stdout.write(self.style.ERROR(KO + '%s : erreur au rendu' % u.username))
                self.stdout.write(traceback.format_exc())
                continue
            # Ne compter que les entrées de la BARRE LATÉRALE : la barre du haut
            # (recherche, alertes, messages, profil) contient aussi des nav-link.
            sidebar = 'accordionSidebar' in html
            if sidebar:
                debut = html.index('accordionSidebar')
                fin = html.find('<!-- End of Sidebar -->', debut)
                bloc = html[debut:fin if fin != -1 else len(html)]
            else:
                bloc = ''
            onglets = bloc.count('nav-link')
            accueil = 'Accueil' in bloc
            self.stdout.write('\n  --- %s : HTTP %s ---' % (u.username, resp.status_code))
            self.stdout.write(INFO + 'barre latérale rendue : %s | entrées de menu : %d | « Accueil » : %s'
                              % (sidebar, onglets, accueil))
            if accueil and onglets > 0:
                self.stdout.write(OK + 'les onglets SORTENT pour cette session -> chaîne '
                                       'affectations / session active / template OK.')
            else:
                self._problème('%s : aucun onglet au rendu' % u.username)
                self.stdout.write(self.style.ERROR(
                    KO + 'aucun onglet au rendu -> vérifier les étapes 1 à 4 ci-dessus,\n'
                    '         et notamment que le main.html du serveur est bien à jour.'))

    def _role_codes(self):
        try:
            return importlib.import_module('stock.contexts').ROLE_CODES
        except Exception:
            return set()

    # ------------------------------------------------------------------
    def _problème(self, texte):
        self.problemes.append(texte)

    def _conclusion(self):
        self._titre('CONCLUSION')
        if not self.problemes:
            self.stdout.write(self.style.SUCCESS('  Aucun problème détecté sur cette base/fichiers.'))
            return
        self.stdout.write(self.style.ERROR('  %d problème(s) détecté(s) :' % len(self.problemes)))
        for p in self.problemes:
            self.stdout.write('    - %s' % p)
