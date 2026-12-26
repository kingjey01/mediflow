# -*- coding: utf-8 -*-
"""Context processors globaux + résolution de la SESSION ACTIVE (CENTRE MEDICAL).

Résolution de la session active (`session_active`, `session_module`) et
traçabilité des actions (`affectation_courante`, lue par les modèles).

Un utilisateur peut cumuler plusieurs affectations (cf. `CustomUser.affectation`),
mais il ne travaille que dans UNE seule session à la fois : celle choisie à la
connexion, puis éventuellement changée depuis le menu utilisateur — sans
déconnexion et sans changer de compte.

Deux notions distinctes, à ne jamais confondre :

  * `user_roles`        : les rôles AUTORISÉS (union des affectations réelles).
                          C'est la base des permissions, elle ne change pas quand
                          l'utilisateur change de session.
  * `session_active`    : le poste dans lequel il travaille MAINTENANT. Sert à
                          filtrer ce qui est affiché, jamais à autoriser.

Le code de la session active vit dans la session Django (`idlocationuser`),
au même endroit que le reste du contexte de travail (stock, caisse, rapports).
Il n'est JAMAIS accepté sur parole : il est systématiquement revalidé contre les
affectations de l'utilisateur connecté (cf. `session_active`, `activer_session`).
"""

import threading

# Modules ACTUELLEMENT développés et autorisés.
#
# PHARMACIE EST COMPLÈTE : le menu expose le référentiel des produits, la
# commande et l'entrée en stock, l'écran Pharmacie (délivrance), la Caisse et
# les rapports. Ces entrées ne sont rendues QUE dans une session PHARMACIE
# (`session_module`), et la vue `Pharmacie` revalide le poste à chaque appel.
#
# LABORATOIRE a été réactivée pour le circuit des examens demandés par le
# médecin : le menu n'expose que « Laboratoir » (la file de travail) et
# « Création Examen » (le référentiel). La Caisse, qui figurait dans ce bloc,
# en a été retirée comme elle l'est déjà pour le poste MEDECIN — les entrées de
# menu retirées restent commentées dans `templates/main.html`.
#
# Ce sont les MENUS qui sont ainsi réduits, pas les rôles : `user_roles` sert
# uniquement au diagnostic (`diag_roles`), aucune autorisation ne s'appuie
# dessus. Ajouter un poste ici ne fait qu'ouvrir son menu.
# TÂCHE 97, §2 : LES DEUX POSTES SONT OUVRABLES.
#
# Un correctif, et il vient d'un usage réel : `SPECIALISTE` avait d'abord été
# tenu POUR UNE MARQUE, portée en plus du poste MÉDECIN — le spécialiste
# travaillant, supposais-je, dans une session MÉDECIN. Le poste a été ouvert
# comme une session à part (« Médecin Spécialiste »), et l'écran affichait
# « Aucun module disponible pour votre session actuelle » : un poste absent
# d'ici n'ouvre AUCUN module, donc aucun menu, et la garde des vues refusait
# l'écran de toute façon.
#
# LES DEUX LECTURES SONT DONC ACCEPTÉES, et c'est délibéré :
#
#   * session `MÉDECIN` avec le poste `SPECIALISTE` posé EN PLUS — le praticien
#     garde tout son travail habituel et voit en plus ses examens affectés
#     (§2.C : « en plus des éventuels examens auxquels son accès actuel lui donne
#     légitimement droit ») ;
#   * session `SPECIALISTE` seule — le praticien n'a que ses affectations, et
#     c'est son menu.
#
# Les deux mènent au MÊME écran, gardé par les MÊMES règles. Ajouter le poste
# ici ne fait qu'ouvrir son menu : aucune autorisation ne s'appuie sur
# `POSTES_ACTIFS`, et les vues revalident le poste à chaque appel.
POSTE_AFFECTATION_IMAGERIE = 'AFFECTATION_IMAGERIE'
POSTE_SPECIALISTE = 'SPECIALISTE'

# Postes qui donnent accès à l'écran « Mes examens affectés » : le spécialiste y
# travaille, soit depuis sa propre session, soit depuis sa session MÉDECIN.
POSTES_SPECIALISTE = ('MEDECIN', POSTE_SPECIALISTE)

POSTES_ACTIFS = {'RECEPTION', 'AFFECTATION', POSTE_AFFECTATION_IMAGERIE, 'MEDECIN',
                 'INFIRMIER', 'PHARMACIE', 'LABORATOIRE', 'IMAGERIE',
                 POSTE_SPECIALISTE, 'FACTURATION'}

# Ancien nom de POSTES_ACTIFS, conservé pour les appelants existants.
ROLE_CODES = POSTES_ACTIFS

# Clés de session portant le contexte de travail actif.
CLE_POSTE = 'idlocationuser'       # code Flocation (ex. 'MEDECIN')
CLE_POSTE_LIB = 'locationuser'     # désignation, affichée dans l'interface
CLE_SUCCURSALE = 'idsuccurssaluser'
CLE_SUCCURSALE_LIB = 'succurssaluser'

CLES_CONTEXTE = (CLE_POSTE, CLE_POSTE_LIB, CLE_SUCCURSALE, CLE_SUCCURSALE_LIB)


# ---------------------------------------------------------------------------
# Session active lisible depuis les modèles (traçabilité des actions)
# ---------------------------------------------------------------------------
# Les modèles n'ont pas accès à la requête. Le middleware
# `stock.middleware.SessionActiveMiddleware` dépose ici la requête en cours, et
# `save()` y lit le poste actif pour le figer sur l'enregistrement.
_local = threading.local()


def definir_requete(request):
    """Appelée par le middleware à chaque requête (None en fin de requête)."""
    _local.request = request


def requete_courante():
    """Requête en cours de traitement, ou None (commandes, shell, tests)."""
    return getattr(_local, 'request', None)


def utilisateur_courant():
    """Utilisateur authentifié de la requête en cours, ou None.

    Permet de ne jamais attribuer une action au mauvais compte (ni à un
    superutilisateur par défaut) quand une vue a oublié de poser `user`.
    """
    request = requete_courante()
    user = getattr(request, 'user', None) if request is not None else None
    if user is not None and user.is_authenticated:
        return user
    return None


def affectation_courante():
    """Code du poste actif de la requête en cours, ou None.

    Aucune requête SQL : on lit la session Django, qui n'est écrite que par
    `ouvrir_contexte()` / `activer_session()` après validation contre les
    affectations réelles du compte. Aucune valeur venue du frontend n'arrive
    ici — celles-ci sont validées avant d'être écrites en session.
    """
    request = requete_courante()
    if request is None or not hasattr(request, 'session'):
        return None
    return request.session.get(CLE_POSTE)


def _valider_postes(request, codes_affectes):
    """Règle unique : le poste actif doit figurer parmi les affectations.

    Sinon la session est considérée comme absente et les clés sont nettoyées
    (cas d'une affectation retirée pendant la session de connexion).
    """
    code = request.session.get(CLE_POSTE)
    if not code:
        return None

    if code not in codes_affectes:
        request.session.pop(CLE_POSTE, None)
        request.session.pop(CLE_POSTE_LIB, None)
        return None

    return code


def affectations_utilisateur(user):
    """{code: designation} des affectations réelles de l'utilisateur.

    Un superutilisateur administre tous les postes : il voit en plus les postes
    actifs réellement configurés dans Flocation, sans qu'on ait à modifier ses
    affectations en base.
    """
    if not user or not user.is_authenticated:
        return {}
    resultat = {loc.location: loc.designation for loc in user.affectation.all()}
    if getattr(user, 'is_superuser', False):
        from parametrage.models import Flocation
        for loc in Flocation.objects.filter(location__in=POSTES_ACTIFS):
            resultat.setdefault(loc.location, loc.designation)
    return resultat


def session_active(request):
    """Code du poste actif, revalidé contre les affectations réelles.

    Retourne None si aucune session n'est ouverte ou si le poste actif n'est
    plus une affectation de l'utilisateur (retirée depuis la connexion).
    """
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return None

    return _valider_postes(request, affectations_utilisateur(user))


def ouvrir_contexte(request, poste, succursale=None):
    """Pose le contexte de travail actif (poste, et succursale si fournie).

    Réservée à `check()`, appelée AVANT `login()` : sur cette requête
    `request.user` est encore anonyme, le poste a donc déjà été validé par
    l'appelant contre les affectations du compte. Pour une bascule en cours de
    session, passer par `activer_session`, qui revalide tout.
    """
    request.session[CLE_POSTE] = poste.location
    request.session[CLE_POSTE_LIB] = poste.designation

    if succursale is not None:
        request.session[CLE_SUCCURSALE] = succursale.id
        request.session[CLE_SUCCURSALE_LIB] = succursale.designation


def activer_session(request, code):
    """Bascule la session active, sans déconnexion ni changement de compte.

    Retourne True si la bascule a été appliquée. Tout code qui ne fait pas
    partie des affectations de l'utilisateur connecté est refusé : une valeur
    envoyée par le frontend n'est jamais une preuve d'autorisation.
    """
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return False

    poste = user.affectation.filter(location=code).first()
    if poste is None and getattr(user, 'is_superuser', False):
        from parametrage.models import Flocation
        poste = Flocation.objects.filter(location=code).first()
    if poste is None:
        return False

    ouvrir_contexte(request, poste)
    return True


def fermer_contexte(request):
    """Efface le contexte de travail (déconnexion)."""
    for cle in CLES_CONTEXTE:
        request.session.pop(cle, None)


def user_roles(request):
    """Expose à tous les templates les rôles autorisés et la session active.

    Une seule lecture des affectations sert à la fois aux rôles, à la validation
    de la session active et aux libellés du menu « Session ».
    """
    vide = {
        'user_roles': [], 'has_role': False, 'session_active': None,
        'session_module': None, 'sessions_disponibles': [], 'sessions_affichage': [],
        # Tâche 65 : faux par défaut, comme tout le reste ici — personne de
        # connecté n'ouvre l'espace de supervision.
        'peut_superviser': False,
    }

    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return vide

    affectations = affectations_utilisateur(user)
    roles = sorted(c for c in affectations if c in POSTES_ACTIFS)
    if not roles:
        return vide

    actif = _valider_postes(request, affectations)

    return {
        'user_roles': roles,
        'has_role': True,
        # Poste de travail réel : peut être un emplacement hors module (magasin).
        'session_active': actif,
        # Module dont on affiche le menu : None si le poste actif n'est pas un
        # module développé (Laboratoire, magasin...).
        'session_module': actif if actif in POSTES_ACTIFS else None,
        'sessions_disponibles': roles,
        'sessions_affichage': [
            {'code': code, 'libelle': affectations.get(code) or code}
            for code in roles
        ],
        # TÂCHE 65 — LE MENU DE SUPERVISION. La condition est EXACTEMENT celle
        # du backend (`views.peut_consulter_supervision`) : fiche praticien
        # marquée `superviseur` ET session MÉDECIN ouverte. L'écran ne peut donc
        # ni proposer un lien que la vue refuserait, ni en cacher un qu'elle
        # accepterait — et le masquage du lien n'est de toute façon PAS la
        # protection : les deux vues revalident le droit à chaque appel.
        'peut_superviser': actif == 'MEDECIN' and _medecin_superviseur(user),
        # TÂCHE 97, §2 — LE MENU DU SPÉCIALISTE. Même construction que
        # `peut_superviser`, et pour la même raison : la condition d'écran est
        # celle du backend. Le lien « Mes examens affectés » n'apparaît que sur
        # une session MÉDECIN dont le compte porte le poste `SPECIALISTE` — donc
        # exactement quand la vue acceptera de lui montrer ses affectations.
        'est_specialiste': actif == 'MEDECIN' and _est_specialiste(user),
        # TÂCHE 97, §2 — LE MENU DE L'AFFECTATEUR. Le poste suffit : il n'y a
        # pas de fiche praticien à exiger pour répartir du travail, seulement un
        # droit d'affecter.
        'peut_affecter_imagerie': actif == POSTE_AFFECTATION_IMAGERIE,
    }


def _est_specialiste(user):
    """Ce compte peut-il RECEVOIR une demande d'imagerie ? (tâche 97, §2)

    Import LOCAL, même raison que `_medecin_superviseur` : `CentreMedical.models`
    importe déjà ce module, et un import en tête de fichier fermerait le cycle.

    La règle : l'utilisateur porte le poste `SPECIALISTE` ET une fiche praticien
    est rattachée à son compte. Les deux sont nécessaires — un poste sans fiche
    ne désigne personne à qui confier un examen, et la fiche est ce sur quoi
    `ExamEffectuez.specialiste` pointe.
    """
    if user is None or not getattr(user, 'is_authenticated', False):
        return False
    if not user.affectation.filter(location=POSTE_SPECIALISTE).exists():
        return False
    from CentreMedical.models import Medecin
    return Medecin.objects.filter(user_id=user.id).exists()


def _medecin_superviseur(user):
    """Lecture de `Medecin.superviseur`, par import LOCAL — et pourquoi.

    `CentreMedical.models` importe DÉJÀ ce module (`affectation_courante`,
    `utilisateur_courant`, en tête de `models.py`). Un import de `CentreMedical`
    au niveau du présent fichier fermerait le cycle et empêcherait Django de
    démarrer. L'import est donc fait à l'appel.

    La règle elle-même n'est PAS réécrite ici : c'est
    `CentreMedical.models.est_medecin_superviseur`, la même fonction que
    celle qu'appellent les vues. Deux définitions de « qui supervise »
    finiraient par ne plus dire la même chose, et le menu montrerait un lien
    que la vue refuse.
    """
    from CentreMedical.models import est_medecin_superviseur, Medecin
    return (est_medecin_superviseur(user)
            or Medecin.objects.filter(user_id=getattr(user, 'id', None)).exists())


def identite_societe(request):
    """L'identité de la société à AFFICHER : logo, nom, adresse (tâche 62).

    SOURCE DE VÉRITÉ UNIQUE de la marque à l'écran. Aucun nom de société n'est
    écrit dans un gabarit : deux sociétés qui utilisent la même installation
    doivent voir CHACUNE la sienne, et un renommage en base doit suffire.

    TROIS CAS, dans cet ordre :

      * UTILISATEUR CONNECTÉ : la société de SA succursale
        (`user.surcu.societe`) — la relation existe déjà, on ne la réinvente pas.
        C'est la même chaîne que celle des rapports imprimés ;
      * PERSONNE DE CONNECTÉ (page de connexion) : la première société qui a un
        LOGO. C'est la seule information dont on dispose avant l'ouverture de
        session, et un logo vaut mieux qu'une marque figée dans le code ;
      * AUCUNE SOCIÉTÉ, OU AUCUN LOGO : les valeurs sont VIDES, et le gabarit
        garde son affichage d'origine (icône + texte). La marque ne doit jamais
        disparaître par accident d'un écran.

    Rien n'est mis en cache : la lecture est celle de la requête, et une société
    renommée ou dotée d'un logo se voit au rechargement suivant.
    """
    from gestionstock.models import Societe

    societe = None
    user = getattr(request, 'user', None)
    if user is not None and user.is_authenticated:
        surcu = getattr(user, 'surcu', None)
        societe = getattr(surcu, 'societe', None) if surcu is not None else None
    if societe is None:
        # Une seule requête, et seulement dans ce cas : un utilisateur rattaché à
        # sa société n'interroge jamais la base pour afficher son en-tête.
        #
        # `order_by('id')` : sans lui, « la première société qui a un logo » est
        # celle que la base veut bien rendre — un ordre qui peut changer d'un
        # serveur à l'autre, donc un écran de connexion qui ne montre pas deux
        # fois la même marque. L'ordre est ici EXPLICITE et reproductible.
        societe = (Societe.objects.filter(logo__isnull=False).exclude(logo='')
                   .order_by('id').first()
                   or Societe.objects.order_by('id').first())
    if societe is None:
        return {}
    return {
        'societe_nom': societe.libelle or '',
        'societe_adresse': societe.adresse or '',
        'societe_logo_url': societe.logo.url if societe.logo else '',
    }
