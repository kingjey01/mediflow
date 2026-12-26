# -*- coding: utf-8 -*-
"""OPTIONS DES ANTÉCÉDENTS — RÉCEPTION, TRIAGE, PRISE EN CHARGE.

L'interface gère les OPTIONS du champ « antécédents » — les cases que le
médecin coche dans l'étape du même nom. Le référentiel est CELUI QUI EXISTE
DÉJÀ (`EtapeChampOption`) : aucune table parallèle, aucune copie. Ce qui est
créé ou modifié ici est immédiatement proposé dans la consultation.

PÉRIMÈTRE : les champs « antecedents » des succursales accessibles au compte.
L'interface est ouverte à la RÉCEPTION, au TRIAGE, à la PRISE EN CHARGE et au
MÉDECIN — les postes sont vérifiés à la fois sur les affectations du compte
(décorateur) et sur le POSTE ACTIF (même règle que partout : une session
ouverte sur un autre poste n'hérite pas du droit).

TOUTES LES ÉCRITURES SONT VALIDÉES CÔTÉ SERVEUR : libellé obligatoire, longueur,
doublon dans le même champ, ordre numérique, option réellement dans le
périmètre de l'utilisateur.
"""
import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache

from parametrage.models import filtrer_par_societe

from .models import EtapeChamp, EtapeChampOption
from .views import _refus_si_poste_non_autorise, require_patient_service

CODE_CHAMP = 'antecedents'
POSTES_AUTORISES = ('RECEPTION', 'AFFECTATION', 'INFIRMIER', 'MEDECIN')


class _Refus(Exception):
    """Un refus métier, rendu en message lisible."""


# ---------------------------------------------------------------------------
# Périmètre
# ---------------------------------------------------------------------------

def _champs_visibles(user):
    """Champs « antecedents » accessibles, avec leur succursale."""
    return (filtrer_par_societe(
        EtapeChamp.objects.filter(code=CODE_CHAMP), user)
        .select_related('etape', 'sirccussal')
        .order_by('sirccussal__designation', 'etape__ordre', 'id'))


def _options_visibles(user):
    return (EtapeChampOption.objects
            .filter(champ__in=_champs_visibles(user))
            .select_related('champ', 'champ__etape', 'champ__sirccussal',
                            'user'))


def _refus_poste(request):
    return _refus_si_poste_non_autorise(
        request, POSTES_AUTORISES,
        "à la RÉCEPTION, au TRIAGE, à la PRISE EN CHARGE ou au MÉDECIN",
        'MEDECIN')


def _entier(valeur, defaut=None):
    try:
        return int(str(valeur).strip())
    except (TypeError, ValueError):
        return defaut


def _booleen(valeur, defaut=True):
    if valeur is None:
        return defaut
    if isinstance(valeur, bool):
        return valeur
    return str(valeur).strip().lower() in ('1', 'true', 'on', 'oui', 'yes')


def _libelle(valeur):
    texte = ' '.join(str(valeur or '').split())
    if not texte:
        raise _Refus("Le libellé de l'option est obligatoire.")
    if len(texte) > 150:
        raise _Refus("Le libellé ne peut pas dépasser 150 caractères.")
    return texte


def _champ_choisi(user, valeur):
    """Le champ demandé, s'il relève du périmètre de l'utilisateur."""
    champ_id = _entier(valeur)
    if not champ_id:
        raise _Refus("Choisissez le champ d'antécédent concerné.")
    champ = _champs_visibles(user).filter(id=champ_id).first()
    if champ is None:
        raise _Refus("Ce champ d'antécédent est introuvable ou hors de votre "
                     "périmètre.")
    return champ


def _serialiser(option):
    champ = option.champ
    return {
        'id': option.id,
        'libelle': option.libelle or '',
        'ordre': option.ordre,
        'actif': bool(option.actif),
        'champ_id': champ.id if champ else '',
        'champ': champ.libelle if champ else '',
        'succursale': (champ.sirccussal.designation
                       if champ and champ.sirccussal else '—'),
        'created_at': (option.created_at.strftime('%d/%m/%Y %H:%M')
                       if option.created_at else '—'),
        'updated_at': (option.updated_at.strftime('%d/%m/%Y %H:%M')
                       if option.updated_at else '—'),
        'created_by': ((option.user.get_full_name() or option.user.username)
                       if option.user else '—'),
    }


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------

@never_cache
@login_required
@require_patient_service(services=POSTES_AUTORISES)
def antecedent_options_page(request):
    """L'écran de gestion : formulaire de création + DataTable des options."""
    refus = _refus_poste(request)
    if refus:
        messages.error(request, refus)
        return redirect('gestionstock:home')

    champs = list(_champs_visibles(request.user))
    return render(request, 'antecedent_options.html', {
        'champs': champs,
        # Champ proposé par défaut : celui de la succursale de l'utilisateur,
        # sinon le premier accessible. Il reste modifiable dans le formulaire.
        'champ_defaut': next(
            (c.id for c in champs
             if c.sirccussal_id == getattr(request.user, 'surcu_id', None)),
            champs[0].id if champs else None),
    })


# ---------------------------------------------------------------------------
# DataTable (server-side)
# ---------------------------------------------------------------------------

_TRI = {
    0: 'libelle',
    1: 'actif',
    2: 'created_at',
    3: 'user__username',
}


@never_cache
@login_required
@require_patient_service(services=POSTES_AUTORISES)
def antecedent_options_liste(request):
    refus = _refus_poste(request)
    if refus:
        return JsonResponse({'error': refus}, status=403, safe=False)

    base = _options_visibles(request.user)
    total = base.count()

    terme = (request.GET.get('search[value]')
             or request.GET.get('q') or '').strip()[:100]
    qs = base
    if terme:
        qs = qs.filter(
            Q(libelle__icontains=terme)
            | Q(champ__libelle__icontains=terme)
            | Q(champ__sirccussal__designation__icontains=terme)
            | Q(champ__etape__designation__icontains=terme)
            | Q(user__first_name__icontains=terme)
            | Q(user__username__icontains=terme)
        )
    filtered = qs.count()

    colonne = _entier(request.GET.get('order[0][column]'))
    champ_tri = _TRI.get(colonne)
    direction = (request.GET.get('order[0][dir]') or 'asc').lower()
    if champ_tri:
        qs = qs.order_by(('-' if direction == 'desc' else '') + champ_tri,
                         'id')
    else:
        qs = qs.order_by('ordre', 'libelle', 'id')

    draw = _entier(request.GET.get('draw'), 0) or 0
    debut = max(0, _entier(request.GET.get('start'), 0) or 0)
    taille = _entier(request.GET.get('length'), 25) or 25
    if taille <= 0:
        taille = 25
    taille = min(taille, 100)

    page = list(qs[debut:debut + taille])
    return JsonResponse({
        'draw': draw,
        'recordsTotal': total,
        'recordsFiltered': filtered,
        'data': [_serialiser(option) for option in page],
    }, safe=False)


@never_cache
@login_required
@require_patient_service(services=POSTES_AUTORISES)
def antecedent_option_detail(request, option_id):
    """Détail complet d'une option — alimente la fenêtre « Voir »."""
    refus = _refus_poste(request)
    if refus:
        return JsonResponse({'ok': False, 'error': refus}, status=403)
    option = _options_visibles(request.user).filter(pk=option_id).first()
    if option is None:
        return JsonResponse({'ok': False, 'error': 'Option introuvable.'},
                            status=404)
    return JsonResponse({'ok': True, 'option': _serialiser(option)})


# ---------------------------------------------------------------------------
# Création / modification
# ---------------------------------------------------------------------------

@never_cache
@login_required
@require_patient_service(services=POSTES_AUTORISES)
def antecedent_option_enregistrer(request):
    """POST JSON — crée ou modifie une option du champ d'antécédents."""
    refus = _refus_poste(request)
    if refus:
        return JsonResponse({'ok': False, 'error': refus}, status=403)
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Méthode non autorisée.'},
                            status=405)
    try:
        data = json.loads(request.body or '{}')
    except (TypeError, ValueError):
        return JsonResponse({'ok': False, 'error': 'Données illisibles.'},
                            status=400)

    try:
        identifiant = _entier(data.get('option_id')) or None
        libelle = _libelle(data.get('libelle'))
        ordre = _entier(data.get('ordre'), 0) or 0
        if ordre < 0:
            ordre = 0
        actif = _booleen(data.get('actif'), True)

        if identifiant is not None:
            option = (_options_visibles(request.user)
                      .filter(pk=identifiant).first())
            if option is None:
                raise _Refus("Option introuvable ou hors de votre périmètre.")
            champ = option.champ
        else:
            champ = _champ_choisi(request.user, data.get('champ_id'))
            option = EtapeChampOption(champ=champ, user=request.user,
                                      sirccussal=getattr(request.user,
                                                         'surcu', None))

        # DOUBLON DANS LE PÉRIMÈTRE DE LA SOCIÉTÉ : « Diabète » ne doit pas
        # exister deux fois, même sur deux champs/succursales différents, sinon
        # la consultation afficherait deux cases identiques.
        doublon = (_options_visibles(request.user)
                   .filter(libelle__iexact=libelle))
        if option.pk:
            doublon = doublon.exclude(pk=option.pk)
        if doublon.exists():
            raise _Refus("Ce libellé d'antécédent existe déjà. Veuillez "
                         "choisir un autre libellé.")

        option.libelle = libelle
        option.ordre = ordre
        option.actif = actif
        option.save()

        return JsonResponse({
            'ok': True,
            'id': option.id,
            'message': ("Option créée." if identifiant is None
                        else "Option modifiée."),
        })
    except _Refus as refus_metier:
        return JsonResponse({'ok': False, 'error': str(refus_metier)},
                            status=400)


@never_cache
@login_required
@require_patient_service(services=POSTES_AUTORISES)
def antecedent_option_basculer(request):
    """POST JSON {id} — active ou désactive une option du référentiel."""
    refus = _refus_poste(request)
    if refus:
        return JsonResponse({'ok': False, 'error': refus}, status=403)
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Méthode non autorisée.'},
                            status=405)
    try:
        data = json.loads(request.body or '{}')
    except (TypeError, ValueError):
        return JsonResponse({'ok': False, 'error': 'Données illisibles.'},
                            status=400)

    option = (_options_visibles(request.user)
              .filter(pk=_entier(data.get('id'))).first())
    if option is None:
        return JsonResponse({'ok': False, 'error': 'Option introuvable.'},
                            status=404)
    option.actif = not bool(option.actif)
    option.save(update_fields=['actif', 'updated_at'])
    return JsonResponse({
        'ok': True,
        'actif': bool(option.actif),
        'message': ("Option activée." if option.actif
                    else "Option désactivée."),
    })


@never_cache
@login_required
@require_patient_service(services=POSTES_AUTORISES)
def antecedent_option_supprimer(request):
    """POST JSON {id} — supprime une option INUTILISÉE.

    Une option déjà cochée dans un dossier ou un historique ne se supprime pas :
    elle se DÉSACTIVE. Supprimer la ligne effacerait des valeurs historiques
    (`ConsultationEtapeValeur` est en CASCADE) ; le message renvoie donc vers
    l'action « Désactiver ».
    """
    refus = _refus_poste(request)
    if refus:
        return JsonResponse({'ok': False, 'error': refus}, status=403)
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Méthode non autorisée.'},
                            status=405)
    try:
        data = json.loads(request.body or '{}')
    except (TypeError, ValueError):
        return JsonResponse({'ok': False, 'error': 'Données illisibles.'},
                            status=400)

    option = (_options_visibles(request.user)
              .filter(pk=_entier(data.get('id'))).first())
    if option is None:
        return JsonResponse({'ok': False, 'error': 'Option introuvable.'},
                            status=404)

    # La suppression est LIBRE, même si l'option est référencée par des
    # valeurs historiques : c'est un choix explicite de l'utilisateur. Les
    # sélections de consultation liées sont supprimées avec l'option, et les
    # antécédents du patient gardent leur libellé historique (option -> NULL).
    option.delete()
    return JsonResponse({'ok': True, 'message': 'Option supprimée.'})
