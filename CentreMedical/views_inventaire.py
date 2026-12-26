# -*- coding: utf-8 -*-
"""INVENTAIRE PHYSIQUE DE LA PHARMACIE.

Le stock théorique vient TOUJOURS de `Fmvts` (via `_stock_pharmacie_agence`) :
aucune seconde table de stock n'est créée. La validation relit le stock courant
sous verrou et crée un mouvement `INV` égal à l'écart nécessaire pour atteindre
la quantité physique comptée. Un inventaire validé n'est plus modifiable.
"""
import json
import uuid

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q, Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from gestionstock.models import (Fajustement, Farticle, Flocation, Fmvts,
                                 InventairePhysique,
                                 LigneInventairePhysique)
from parametrage.models import succursales_accessibles

from .inventaire_report import generer_inventaire_pdf
from .views import _refus_si_pas_pharmacie

ENTREES_INV = ('ACH', 'PAT', 'TRFR', 'INV', 'ENTD')
SORTIES_INV = ('VTE', 'TRTO', 'FACT', 'DECL', 'INV', 'CONS')


def _refus(request):
    return _refus_si_pas_pharmacie(request)


def _scope(request):
    qs = (InventairePhysique.objects
          .select_related('responsable', 'valide_par', 'location'))
    if getattr(request.user, 'is_superuser', False):
        return qs
    if not getattr(request.user, 'surcu_id', None):
        return qs.none()
    return qs.filter(
        Q(sirccussal__in=succursales_accessibles(request.user))
        | Q(sirccussal__isnull=True))


def _articles_pharmacie(request):
    qs = (Farticle.objects
          .filter(LOCATION_id='PHARMACIE', emballagee__isnull=False)
          .select_related('emballagee'))
    if getattr(request.user, 'is_superuser', False):
        return qs
    if not getattr(request.user, 'surcu_id', None):
        return qs.none()
    return qs.filter(
        Q(sirccussal__in=succursales_accessibles(request.user))
        | Q(sirccussal__isnull=True))


def _stocks(articles, agence_id):
    """Stock par (article, emballage), en UNE agrégation de `Fmvts`."""
    codes = [a.article for a in articles]
    qs = Fmvts.objects.filter(location_id='PHARMACIE',
                              article_id__in=codes)
    if agence_id:
        qs = qs.filter(Q(sirccussal_id=agence_id)
                       | Q(sirccussal__isnull=True))
    lignes = (qs.values('article_id', 'emballage_id')
              .annotate(
                  entrees=Sum('qte_entree',
                              filter=Q(ajustement_id__in=ENTREES_INV)),
                  sorties=Sum('qte_sortie',
                              filter=Q(ajustement_id__in=SORTIES_INV))))
    stocks = {}
    for ligne in lignes:
        stocks[(ligne['article_id'], ligne['emballage_id'])] = int(
            float(ligne['entrees'] or 0) - float(ligne['sorties'] or 0))
    return stocks


def _reference():
    return 'INV-%s-%s' % (timezone.localdate().strftime('%Y%m%d'),
                          uuid.uuid4().hex[:6].upper())


def _nombre(valeur):
    if valeur in (None, ''):
        return None
    try:
        valeur = float(str(valeur).replace(',', '.'))
    except (TypeError, ValueError):
        raise ValueError("Quantité invalide.")
    if valeur < 0:
        raise ValueError("La quantité physique ne peut pas être négative.")
    return valeur


@login_required
def inventaire_physique_page(request):
    refus = _refus(request)
    if refus:
        messages.error(request, refus)
        return redirect('gestionstock:home')
    inventaires = _scope(request)
    return render(request, 'inventaire_physique.html', {
        'inventaires': inventaires,
        'nombre_inventaires': inventaires.count(),
    })


@login_required
@require_POST
def inventaire_physique_creer(request):
    refus = _refus(request)
    if refus:
        return JsonResponse({'ok': False, 'error': refus}, status=403)

    articles = list(_articles_pharmacie(request))
    if not articles:
        messages.error(request, "Aucun produit pharmacie à inventorier.")
        return redirect('centremedical:inventaire_physique')

    agence_id = getattr(request.user, 'surcu_id', None)
    stocks = _stocks(articles, agence_id)
    location = Flocation.objects.filter(location='PHARMACIE').first()
    if location is None:
        return JsonResponse(
            {'ok': False, 'error': "Le poste PHARMACIE est introuvable."},
            status=400)

    with transaction.atomic():
        inventaire = InventairePhysique.objects.create(
            reference=_reference(),
            location=location,
            date_inventaire=timezone.localdate(),
            statut='BROUILLON',
            responsable=request.user,
            user=request.user,
            sirccussal=getattr(request.user, 'surcu', None),
        )
        LigneInventairePhysique.objects.bulk_create([
            LigneInventairePhysique(
                inventaire=inventaire,
                article=article,
                emballage=article.emballagee,
                quantite_theorique=stocks.get(
                    (article.article, article.emballagee_id), 0),
                prix_achat_usd=float(article.prix_achat or 0),
                prix_vente_usd=float(article.prix_vente or 0),
                prix_vente_cdf=float(article.prix_vente_cdf or 0),
                user=request.user,
                sirccussal=getattr(request.user, 'surcu', None),
            )
            for article in articles
        ])
    messages.success(request, "Inventaire %s créé." % inventaire.reference)
    return redirect('centremedical:inventaire_physique_detail',
                    pk=inventaire.pk)


@login_required
def inventaire_physique_detail(request, pk):
    refus = _refus(request)
    if refus:
        messages.error(request, refus)
        return redirect('gestionstock:home')
    inventaire = get_object_or_404(_scope(request), pk=pk)
    lignes = (inventaire.lignes
              .select_related('article', 'emballage')
              .order_by('article__designation', 'id'))
    return render(request, 'inventaire_physique_detail.html', {
        'inventaire': inventaire,
        'lignes': lignes,
        'est_brouillon': inventaire.statut == 'BROUILLON',
    })


@login_required
@require_POST
def inventaire_physique_enregistrer(request):
    refus = _refus(request)
    if refus:
        return JsonResponse({'ok': False, 'error': refus}, status=403)
    try:
        donnees = json.loads(request.body or '{}')
    except (TypeError, ValueError):
        return JsonResponse({'ok': False, 'error': 'Requête invalide.'},
                            status=400)
    inventaire_id = donnees.get('id')
    lignes_soumises = donnees.get('lignes') or []
    if not isinstance(lignes_soumises, list):
        return JsonResponse({'ok': False, 'error': 'Requête invalide.'},
                            status=400)

    # VALIDER TOUTES LES VALEURS AVANT D'ÉCRIRE : une quantité invalide en fin
    # de liste ne doit pas laisser les lignes précédentes enregistrées.
    valeurs = {}
    for soumise in lignes_soumises:
        try:
            valeurs[str(soumise.get('id'))] = _nombre(
                soumise.get('quantite_physique'))
        except ValueError as exc:
            return JsonResponse({'ok': False, 'error': str(exc)}, status=400)

    try:
        with transaction.atomic():
            inventaire = (_scope(request).select_for_update(of=('self',))
                          .filter(pk=inventaire_id).first())
            if inventaire is None:
                return JsonResponse({'ok': False,
                                     'error': 'Inventaire introuvable.'},
                                    status=404)
            if inventaire.statut != 'BROUILLON':
                return JsonResponse({'ok': False,
                                     'error': 'Un inventaire validé ne se '
                                              'modifie plus.'}, status=400)
            lignes = {str(l.pk): l for l in
                      LigneInventairePhysique.objects
                      .select_for_update()
                      .filter(inventaire=inventaire,
                              pk__in=list(valeurs))}
            for identifiant, quantite in valeurs.items():
                ligne = lignes.get(identifiant)
                if ligne is None:
                    continue
                ligne.quantite_physique = quantite
                ligne.save(update_fields=['quantite_physique', 'ecart',
                                          'updated_at'])
            return JsonResponse({'ok': True,
                                 'message': 'Comptages enregistrés.'})
    except Exception as exc:
        return JsonResponse({'ok': False,
                             'error': "L'enregistrement a échoué : %s" % exc},
                            status=500)


@login_required
@require_POST
def inventaire_physique_valider(request):
    refus = _refus(request)
    if refus:
        return JsonResponse({'ok': False, 'error': refus}, status=403)
    try:
        donnees = json.loads(request.body or '{}')
    except (TypeError, ValueError):
        return JsonResponse({'ok': False, 'error': 'Requête invalide.'},
                            status=400)

    with transaction.atomic():
        inventaire = (_scope(request).select_for_update(of=('self',))
                      .filter(pk=donnees.get('id')).first())
        if inventaire is None:
            return JsonResponse({'ok': False, 'error': 'Inventaire introuvable.'},
                                status=404)
        if inventaire.statut != 'BROUILLON':
            return JsonResponse({'ok': False,
                                 'error': 'Cet inventaire est déjà validé.'},
                                status=400)

        lignes = list(inventaire.lignes.select_related(
            'article', 'emballage').order_by('id'))
        comptees = [l for l in lignes if l.quantite_physique is not None]
        if not comptees:
            return JsonResponse(
                {'ok': False, 'error': 'Aucune quantité physique saisie : '
                                       'l’inventaire ne peut pas être validé.'},
                status=400)

        # Verrou sur les fiches produits, puis lecture du stock COURANT.
        article_ids = [l.article_id for l in comptees if l.article_id]
        list(Farticle.objects.select_for_update()
             .filter(pk__in=article_ids).order_by('pk'))
        articles = [l.article for l in comptees if l.article is not None]
        stocks = _stocks(articles, inventaire.sirccussal_id
                         or getattr(request.user, 'surcu_id', None))

        ajustement_inv, _ = Fajustement.objects.get_or_create(
            ajustement='INV', defaults={'designation': 'Inventaire'})
        location = inventaire.location or Flocation.objects.filter(
            location='PHARMACIE').first()
        if location is None:
            return JsonResponse(
                {'ok': False, 'error': "Le poste PHARMACIE est introuvable."},
                status=400)
        taux = None
        if location is not None:
            taux = location.txchange
        if not taux and getattr(request.user, 'surcu', None):
            societe = getattr(request.user.surcu, 'societe', None)
            taux = getattr(societe, 'taux_change', None) if societe else None

        ajustees = 0
        for ligne in comptees:
            article = ligne.article
            if article is None:
                continue
            stock_actuel = stocks.get((article.article,
                                       ligne.emballage_id), 0)
            ligne.quantite_theorique_validation = stock_actuel
            delta = float(ligne.quantite_physique) - float(stock_actuel)
            if delta:
                ajustees += 1
                valeur = abs(delta)
                Fmvts.objects.create(
                    location=location,
                    periode=inventaire.date_inventaire.strftime('%Y%m'),
                    datemvt=inventaire.date_inventaire.strftime('%d/%m/%Y'),
                    ndatemvt=int(inventaire.date_inventaire.strftime('%Y%m%d')),
                    bordereau=(inventaire.reference or '')[:25],
                    requisition=(inventaire.reference or '')[:25],
                    document=(inventaire.reference or '')[:50],
                    ajustement=ajustement_inv,
                    article=article,
                    emballage=ligne.emballage,
                    qte_entree=valeur if delta > 0 else None,
                    qte_sortie=valeur if delta < 0 else None,
                    prix_achat=float(ligne.prix_achat_usd or 0),
                    prix_vente=0,
                    devise='USD',
                    txchange=taux,
                    description=("Inventaire physique %s"
                                 % (inventaire.reference or ''))[:100],
                    codeuser=request.user,
                    user=request.user,
                    sirccussal=(inventaire.sirccussal
                                or getattr(request.user, 'surcu', None)),
                )
            ligne.save(update_fields=['quantite_theorique_validation',
                                      'ecart', 'updated_at'])

        inventaire.statut = 'VALIDE'
        inventaire.valide_par = request.user
        inventaire.date_validation = timezone.now()
        inventaire.save(update_fields=['statut', 'valide_par',
                                       'date_validation', 'updated_at'])

    return JsonResponse({
        'ok': True,
        'message': "Inventaire validé : %s ajustement(s) enregistré(s)."
                   % ajustees,
        'ajustees': ajustees,
    })


@login_required
def inventaire_physique_pdf(request, pk):
    refus = _refus(request)
    if refus:
        return HttpResponse(refus, status=403)
    inventaire = get_object_or_404(_scope(request), pk=pk)
    pdf = generer_inventaire_pdf(inventaire, request)
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = (
        'inline; filename="inventaire_%s.pdf"' % inventaire.reference)
    return response
