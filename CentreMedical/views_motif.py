# -*- coding: utf-8 -*-
"""CRÉATION DES MOTIFS — TRIAGE (tâche 140).

LE RÉFÉRENTIEL EST CELUI QUI EXISTE DÉJÀ (`MotifPassage`). Aucune table
parallèle : les motifs créés ici sont immédiatement visibles dans l'endpoint
`motifs_passage`, donc dans les formulaires de réception et de triage, selon
les services associés.

TOUT EST VALIDÉ CÔTÉ SERVEUR : libellé obligatoire, au moins un service, services
réellement accessibles à l'utilisateur, doublon de libellé refusé. Les requêtes
de liste utilisent `select_related`/`prefetch_related` pour éviter le N+1.
"""
import json
import re
import unicodedata

from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache

from parametrage.models import filtrer_par_societe

from .models import MotifPassage, ServiceSoin
from .views import require_patient_service

# L'onglet est ouvert au TRIAGE uniquement (consigne utilisateur).
POSTES_AUTORISES = ('AFFECTATION',)


# ---------------------------------------------------------------------------
# Sécurité et aide à la validation
# ---------------------------------------------------------------------------

class _Refus(Exception):
    """Un refus métier, transformé en réponse JSON lisible."""


def _motifs(user):
    return filtrer_par_societe(MotifPassage.objects, user)


def _services(user):
    return filtrer_par_societe(ServiceSoin.objects, user)


def _entier(valeur, defaut=None):
    try:
        return int(str(valeur).strip())
    except (TypeError, ValueError):
        return defaut


def _texte(valeur, longueur, libelle, obligatoire=False):
    """Texte nettoyé et borné. Une valeur absente n'est jamais inventée."""
    texte = ('' if valeur is None else str(valeur)).strip()
    if obligatoire and not texte:
        raise _Refus("Le %s est obligatoire." % libelle)
    if len(texte) > longueur:
        raise _Refus("Le %s ne peut pas dépasser %s caractères."
                     % (libelle, longueur))
    return texte or None


def _booleen(valeur, defaut=True):
    if valeur is None:
        return defaut
    if isinstance(valeur, bool):
        return valeur
    return str(valeur).strip().lower() in ('1', 'true', 'on', 'oui', 'yes')


# ---------------------------------------------------------------------------
# Codes des motifs
# ---------------------------------------------------------------------------

def _normaliser_code(valeur):
    """Code saisi : ASCII, majuscules, espaces remplacés par `_`."""
    texte = (unicodedata.normalize('NFKD', valeur or '')
             .encode('ascii', 'ignore').decode())
    texte = re.sub(r'\s+', '_', texte.strip()).upper()
    return texte[:50]


def _slug_code(designation):
    """Base de code dérivée du libellé : CONSULTATION_INITIALE, etc."""
    texte = (unicodedata.normalize('NFKD', designation or '')
             .encode('ascii', 'ignore').decode())
    texte = re.sub(r'[^A-Za-z0-9]+', '_', texte).strip('_').upper()
    return (texte or 'MOTIF')[:46]


def _premier_code_libre(base, exclure_pk=None):
    """Le premier code libre GLOBALEMENT (toutes sociétés confondues)."""
    for suffixe in range(0, 1000):
        candidat = base if suffixe == 0 else ('%s_%d' % (base[:46], suffixe))
        candidat = candidat[:50]
        qs = MotifPassage.objects.filter(code__iexact=candidat)
        if exclure_pk:
            qs = qs.exclude(pk=exclure_pk)
        if not qs.exists():
            return candidat
    raise _Refus("Impossible de générer un code unique.")


def _serialiser(motif, complet=False):
    services = list(motif.services.all())
    ligne = {
        'id': motif.id,
        'designation': motif.designation or '',
        'code': motif.code or '',
        'services_libelle': ', '.join(s.designation or s.code or '—'
                                      for s in services),
        'services_ids': [s.id for s in services],
        'ordre': motif.ordre,
        'actif': bool(motif.actif),
        'created_at': (motif.created_at.strftime('%d/%m/%Y %H:%M')
                       if motif.created_at else '—'),
        'created_by': ((motif.user.get_full_name()
                        or motif.user.username) if motif.user else '—'),
    }
    if complet:
        ligne.update({
            'description': motif.description or '',
            'updated_at': (motif.updated_at.strftime('%d/%m/%Y %H:%M')
                           if motif.updated_at else '—'),
        })
    return ligne


# ---------------------------------------------------------------------------
# Page : formulaire + DataTable
# ---------------------------------------------------------------------------

@never_cache
@login_required
@require_patient_service(services=POSTES_AUTORISES)
def motifs_passage_creer(request):
    """L'onglet « Création des motifs » — réservé au TRIAGE."""
    services = (_services(request.user).filter(actif=True)
                .order_by('ordre', 'designation'))
    return render(request, 'motifs_passage.html', {
        'services': services,
    })


# ---------------------------------------------------------------------------
# Liste DataTable (server-side)
# ---------------------------------------------------------------------------

def _recherche(request):
    return (request.GET.get('q') or request.GET.get('search[value]') or ''
            ).strip()[:100]


# Index de colonne DataTable -> champ ORM. Les services ne sont pas triables.
_TRI = {
    0: 'designation',
    1: 'code',
    3: 'ordre',
    4: 'actif',
    5: 'created_at',
}


@never_cache
@login_required
@require_patient_service(services=POSTES_AUTORISES)
def motifs_passage_liste(request):
    """Liste des motifs au format DataTables, la plus récente d'abord."""
    user = request.user
    base = (_motifs(user).select_related('user')
            .prefetch_related('services'))
    total = base.count()

    terme = _recherche(request)
    qs = base
    if terme:
        qs = qs.filter(
            Q(designation__icontains=terme)
            | Q(code__icontains=terme)
            | Q(services__designation__icontains=terme)
        ).distinct()
    filtered = qs.count()

    colonne = _entier(request.GET.get('order[0][column]'))
    champ = _TRI.get(colonne)
    if champ:
        direction = (request.GET.get('order[0][dir]') or 'asc').lower()
        qs = qs.order_by(('-' if direction == 'desc' else '') + champ)
    else:
        # ORDRE CHRONOLOGIQUE DÉCROISSANT demandé par la tâche.
        qs = qs.order_by('-created_at', '-id')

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
        'data': [_serialiser(motif) for motif in page],
    })


@never_cache
@login_required
@require_patient_service(services=POSTES_AUTORISES)
def motif_passage_detail(request, motif_id):
    """Détail complet d'un motif — pour « Voir » et « Modifier »."""
    motif = (_motifs(request.user).select_related('user')
             .prefetch_related('services').filter(pk=motif_id).first())
    if motif is None:
        return JsonResponse({'ok': False, 'error': 'Motif introuvable.'},
                            status=404)
    return JsonResponse({'ok': True, 'motif': _serialiser(motif, complet=True)})


# ---------------------------------------------------------------------------
# Création / modification
# ---------------------------------------------------------------------------

@never_cache
@login_required
@require_patient_service(services=POSTES_AUTORISES)
def motif_passage_enregistrer(request):
    """POST JSON — crée ou modifie un motif et ses services."""
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Méthode non autorisée.'},
                            status=405)
    try:
        data = json.loads(request.body or '{}')
    except (TypeError, ValueError):
        return JsonResponse({'ok': False, 'error': 'Données illisibles.'},
                            status=400)

    user = request.user
    try:
        motif_id = data.get('motif_id')
        motif_id = _entier(motif_id) if motif_id not in (None, '', 0, '0') else None

        designation = _texte(data.get('designation'), 150,
                             "libellé du motif", obligatoire=True)
        # CODE : s'il est saisi, il est normalisé et vérifié UNIQUE (insensible
        # à la casse, toutes sociétés). S'il est vide, il sera généré à partir
        # du libellé, ou conservé tel quel lors d'une modification.
        code_saisi = _texte(data.get('code'), 50, 'code')
        code_normalise = None
        if code_saisi:
            code_normalise = _normaliser_code(code_saisi)
            if not re.fullmatch(r'[A-Z0-9_-]+', code_normalise or ''):
                raise _Refus("Le code ne peut contenir que des lettres, "
                             "chiffres, tirets et underscores.")
            doublon_code = MotifPassage.objects.filter(
                code__iexact=code_normalise)
            if motif_id is not None:
                doublon_code = doublon_code.exclude(pk=motif_id)
            if doublon_code.exists():
                raise _Refus("Ce code est déjà utilisé par un autre motif.")

        description = _texte(data.get('description'), 5000, 'description')
        ordre = _entier(data.get('ordre'), 0) or 0
        if ordre < 0:
            ordre = 0
        actif = _booleen(data.get('actif'), True)

        identifiants = []
        for valeur in (data.get('services') or []):
            identifiant = _entier(valeur)
            if identifiant is not None and identifiant not in identifiants:
                identifiants.append(identifiant)
        if not identifiants:
            raise _Refus("Sélectionnez au moins un service.")
        services = list(_services(user).filter(id__in=identifiants))
        trouves = {service.id for service in services}
        if trouves != set(identifiants):
            raise _Refus("Un des services sélectionnés n'existe pas ou ne "
                         "relève pas de votre périmètre.")

        with transaction.atomic():
            if motif_id is not None:
                motif = (_motifs(user).select_for_update()
                         .filter(pk=motif_id).first())
                if motif is None:
                    raise _Refus("Motif introuvable.")
            else:
                motif = MotifPassage(
                    sirccussal=getattr(user, 'surcu', None), user=user)

            # DOUBLON : même libellé, sans tenir compte de la casse, dans le
            # même périmètre. On exclut le motif en cours de modification.
            doublon = _motifs(user).filter(designation__iexact=designation)
            if motif.pk:
                doublon = doublon.exclude(pk=motif.pk)
            if doublon.exists():
                raise _Refus("Un motif avec ce libellé existe déjà.")

            motif.designation = designation
            motif.description = description
            motif.ordre = ordre
            motif.actif = actif

            if code_normalise:
                motif.code = code_normalise
            elif motif.pk and motif.code:
                # MODIFICATION SANS CODE : on conserve le code existant, qui
                # identifie déjà le motif.
                pass
            else:
                motif.code = _premier_code_libre(_slug_code(designation),
                                                 motif.pk)

            # GENERATION AUTOMATIQUE : un autre utilisateur a pu prendre le
            # code entre la vérification et l'écriture. On réessaie avec le
            # prochain code libre, dans un point de sauvegarde.
            tentatives = 1 if code_normalise else 5
            for tentative in range(tentatives):
                try:
                    with transaction.atomic():
                        motif.save()
                        motif.services.set(services)
                    break
                except IntegrityError:
                    if code_normalise:
                        raise _Refus("Ce code est déjà utilisé par un autre "
                                     "motif.")
                    if tentative == tentatives - 1:
                        raise _Refus("Impossible de générer un code unique. "
                                     "Réessayez.")
                    motif.code = _premier_code_libre(
                        _slug_code(designation), motif.pk)

        return JsonResponse({
            'ok': True,
            'id': motif.id,
            'message': ("Motif créé." if motif_id is None
                        else "Motif modifié."),
        })
    except _Refus as refus:
        return JsonResponse({'ok': False, 'error': str(refus)}, status=400)
