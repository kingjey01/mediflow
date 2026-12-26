# -*- coding: utf-8 -*-
"""VENTES EXTERNES — PHARMACIE (tâche 134).

CIRCUIT INDÉPENDANT des prescriptions. Aucun second stock : chaque ligne crée
un `Fmvts` de sortie (`VTE`, déjà compté par `getstockproduit` et
`pharmacie_stats`). Une annulation ajoute des mouvements d'entrée (`ENTD`) et
n'efface jamais les sorties d'origine.

TOUS LES CONTRÔLES SONT CÔTÉ SERVEUR : les prix sont relus dans le catalogue
(le panier n'envoie que l'article et la quantité), le stock est revérifié sous
verrou avant écriture, le paiement doit être intégral, et le jeton de
soumission empêche la double validation.
"""
import json
import uuid

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models import Count, Q, Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache

from gestionstock.models import Fajustement, Farticle, Fmvts, Lot
from parametrage.models import Flocation, succursales_accessibles

from .models import (CompteurVenteExterne, Patient, VenteExterne,
                     VenteExterneLigne)
from .pharmacie_stats import (TYPES_ENTREE, TYPES_SORTIE,
                              taux_change_pharmacie)

LOCATION_PHARMACIE = 'PHARMACIE'
DEVISE_LIBELLES = (('CDF', 'Francs congolais (CDF)'),
                   ('USD', 'Dollars américains (USD)'))
# TÂCHE 148 — VALEUR DE SECOURS DU TAUX, DANS L'UNITÉ DE L'APPLICATION.
#
# L'unité n'est pas le millier : `Flocation.txchange` porte le nombre de CDF
# pour 1 USD (2 300 dans la base locale), et c'est ce nombre que la conversion
# `prix_usd = prix_cdf / taux` attend. Une valeur « 23 » diviserait tous les
# montants par cent. On garde donc 2 300 CDF par USD, jamais écrite en base
# tant que le paramètre existe.
TAUX_CHANGE_SECOURS = 2300.0


# ---------------------------------------------------------------------------
# Périmètre et permissions
# ---------------------------------------------------------------------------

def _refus(request, json_reponse=False):
    """Le refus de poste PHARMACIE, dans le format attendu par l'appelant."""
    from .views import _refus_si_pas_pharmacie
    refus = _refus_si_pas_pharmacie(request)
    if not refus:
        return None
    if json_reponse:
        return JsonResponse({'ok': False, 'error': refus}, status=403)
    messages.error(request, refus)
    return redirect('gestionstock:home')


def _filtre_societe(qs, user):
    """Périmètre de la PHARMACIE : toute la SOCIÉTÉ (tâche 145, étape 2).

    Le catalogue et l'historique sont partagés entre les succursales d'une même
    société. Le STOCK, lui, reste celui de la succursale qui vend — voir
    `_mouvements_stock`.
    """
    if getattr(user, 'surcu_id', None):
        return qs.filter(
            Q(sirccussal__in=succursales_accessibles(user))
            | Q(sirccussal__isnull=True))
    return qs


def _mouvements_stock(user, article=None, emballage=None):
    """Mouvements de stock de la PHARMACIE de la SUCCURSALE de l'utilisateur.

    Le catalogue est commun à la société, mais les quantités ne le sont pas :
    une vente sort le stock du lieu où elle a lieu. On ne fusionne donc pas les
    mouvements des autres succursales.
    """
    qs = Fmvts.objects.filter(location_id=LOCATION_PHARMACIE)
    if article is not None:
        qs = qs.filter(article_id=article)
    if emballage is not None:
        qs = qs.filter(emballage_id=emballage)
    if getattr(user, 'surcu_id', None):
        qs = qs.filter(Q(sirccussal_id=user.surcu_id)
                       | Q(sirccussal__isnull=True))
    return qs


def _stock_succursale(user, article, emballage):
    """Stock réel de la succursale pour un article et un conditionnement."""
    mouvements = _mouvements_stock(user, article, emballage)
    entrees = (mouvements.filter(ajustement_id__in=TYPES_ENTREE)
               .aggregate(total=Sum('qte_entree'))['total'] or 0)
    sorties = (mouvements.filter(ajustement_id__in=TYPES_SORTIE)
               .aggregate(total=Sum('qte_sortie'))['total'] or 0)
    return int(float(entrees) - float(sorties))


def _ventes(user):
    return _filtre_societe(
        VenteExterne.objects.all(), user)


# ---------------------------------------------------------------------------
# Lecture du catalogue et du taux
# ---------------------------------------------------------------------------

def _taux_pharmacie(user=None):
    """TAUX COURANT DE L'ENTREPRISE, source unique des ventes et affichages.

    CHAQUE SOCIÉTÉ A SON TAUX : il est porté par `Societe.taux_change`, et
    c'est lui qui fait foi dès qu'il est paramétré. L'ancien paramètre global
    (`Flocation.txchange` du poste PHARMACIE) reste lu en repli pour les
    sociétés qui n'ont pas encore défini le leur — aucune donnée existante
    n'est ignorée. Si ni l'un ni l'autre n'est renseigné, la valeur de secours
    s'applique ; elle n'est JAMAIS écrite en base.
    """
    return taux_change_pharmacie(user)


def catalogue(user):
    """Le catalogue pharmacie avec STOCK, emballage et prix CDF/USD.

    Deux agrégations groupées donnent le stock de tous les produits, sur le
    même périmètre que `getstockproduit` : aucun appel par produit.
    """
    produits = (_filtre_societe(
        Farticle.objects.filter(LOCATION_id=LOCATION_PHARMACIE), user)
        .select_related('emballagee')
        .filter(emballagee__isnull=False)
        .order_by('designation'))

    # STOCK DE LA SUCCURSALE qui vend : le catalogue est commun à la société,
    # les quantités physiques ne le sont pas.
    mouvements = _mouvements_stock(user)
    entrees = {(a, e): float(t or 0) for a, e, t in (
        mouvements.filter(ajustement_id__in=TYPES_ENTREE)
        .values_list('article_id', 'emballage_id')
        .annotate(total=Sum('qte_entree')))}
    sorties = {(a, e): float(t or 0) for a, e, t in (
        mouvements.filter(ajustement_id__in=TYPES_SORTIE)
        .values_list('article_id', 'emballage_id')
        .annotate(total=Sum('qte_sortie')))}

    succursale = getattr(getattr(user, 'surcu', None), 'designation', '') or ''
    lignes = []
    for produit in produits:
        cle = (produit.article, produit.emballagee_id)
        stock = int(entrees.get(cle, 0) - sorties.get(cle, 0))
        lignes.append({
            'article': produit.article,
            'designation': produit.designation or produit.article,
            'emballage': produit.emballagee_id,
            'emballage_libelle': (produit.emballagee.designation
                                  if produit.emballagee else ''),
            'stock': stock,
            'succursale': succursale,
            'prix_usd': float(produit.prix_vente or 0),
            'prix_cdf': float(produit.prix_vente_cdf or 0),
            'prix_achat': float(produit.prix_achat or 0),
        })
    return lignes


# ---------------------------------------------------------------------------
# Page et recherche d'acheteur
# ---------------------------------------------------------------------------

@never_cache
@login_required
def ventes_externes(request):
    """Nouvelle vente + historique des ventes déjà enregistrées."""
    refus = _refus(request)
    if refus:
        return refus

    ventes = (_ventes(request.user)
              .select_related('patient', 'user', 'annulee_par')
              .prefetch_related('lignes')
              .order_by('-created_at', '-id')[:100])

    # TÂCHE 134, §9 — LES VENTES EXTERNES SONT DISTINCTES des sorties internes.
    # Ces compteurs ne lisent QUE `VenteExterne` : ils ne mélangent ni les
    # prescriptions ni les transferts de stock.
    aujourdhui = timezone.localdate()
    debut_mois = aujourdhui.replace(day=1)
    actives = _ventes(request.user).filter(annulee=False)
    resume = {
        'jour': actives.filter(created_at__date=aujourdhui).aggregate(
            n=Count('id'), cdf=Sum('total_cdf'), usd=Sum('total_usd')),
        'mois': actives.filter(created_at__date__gte=debut_mois).aggregate(
            n=Count('id'), cdf=Sum('total_cdf'), usd=Sum('total_usd')),
    }

    return render(request, 'ventes_externes.html', {
        'catalogue': catalogue(request.user),
        'taux': _taux_pharmacie(request.user),
        'jeton': uuid.uuid4().hex,
        'ventes': ventes,
        'devises': DEVISE_LIBELLES,
        'resume': resume,
    })


@never_cache
@login_required
def ventes_externes_patients(request):
    """Recherche d'un patient EXISTANT pour l'acheteur. Ne crée personne."""
    refus = _refus(request, json_reponse=True)
    if refus:
        return refus
    terme = (request.GET.get('q') or '').strip()
    if len(terme) < 2:
        return JsonResponse({'items': []})
    patients = (Patient.objects
                .filter(sirccussal__in=succursales_accessibles(request.user))
                .filter(Q(nom__icontains=terme) | Q(email__icontains=terme))
                .select_related('sirccussal')
                .order_by('nom')[:10])
    items = []
    for patient in patients:
        numero = (patient.email or '').strip()
        if '@' in numero:
            numero = ''
        items.append({
            'id': patient.id,
            'nom': patient.nom or 'Patient sans nom',
            'numero': numero,
            'succursale': (patient.sirccussal.designation
                           if patient.sirccussal else ''),
        })
    return JsonResponse({'items': items})


# ---------------------------------------------------------------------------
# Enregistrement
# ---------------------------------------------------------------------------

class _Refus(Exception):
    """Un refus métier, transformé en réponse JSON propre."""


def _nombre(valeur, libelle):
    try:
        nombre = float(str(valeur).replace(',', '.').strip())
    except (TypeError, ValueError):
        raise _Refus("%s invalide." % libelle)
    if nombre <= 0:
        raise _Refus("%s doit être supérieur à zéro." % libelle)
    return nombre


def _ajustement_vente(user):
    """La ligne `Fajustement` du code `VTE`, créée une fois si elle manque.

    `VTE` est DÉJÀ compté comme sortie par `getstockproduit` et par
    `pharmacie_stats` : le stock reste donc cohérent sans modifier les
    requêtes existantes.
    """
    # `get_or_create` gère la course dans un point de sauvegarde : une seconde
    # création simultanée ne casse pas la transaction de vente.
    ajustement, _cree = Fajustement.objects.get_or_create(
        ajustement='VTE',
        defaults={'designation': 'Vente', 'mvt': 'S',
                  'sirccussal': getattr(user, 'surcu', None),
                  'user': user})
    return ajustement


def _reponse_vente(vente):
    return JsonResponse({
        'ok': True,
        'reference': vente.reference,
        'facture_url': reverse('centremedical:vente_externe_facture',
                               args=[vente.id]),
        'total_cdf': vente.total_cdf,
        'total_usd': vente.total_usd,
    })


@never_cache
@login_required
def vente_externe_enregistrer(request):
    """POST JSON — valide une vente externe et sort le stock, atomiquement."""
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Méthode non autorisée.'},
                            status=405)
    refus = _refus(request, json_reponse=True)
    if refus:
        return refus

    try:
        data = json.loads(request.body or '{}')
    except (TypeError, ValueError):
        return JsonResponse({'ok': False, 'error': 'Données illisibles.'},
                            status=400)

    jeton = (data.get('jeton') or '').strip()[:64]
    if not jeton:
        return JsonResponse({'ok': False, 'error': 'Jeton de soumission manquant.'},
                            status=400)

    # IDEMPOTENCE : une seconde soumission du même formulaire rend la vente
    # déjà créée, sans nouvelle sortie de stock.
    deja = _ventes(request.user).filter(jeton=jeton).first()
    if deja is not None:
        return _reponse_vente(deja)

    try:
        # --- Acheteur ------------------------------------------------------
        patient = None
        patient_id = data.get('patient_id')
        if patient_id:
            patient = (Patient.objects
                       .filter(id=patient_id,
                               sirccussal__in=succursales_accessibles(request.user))
                       .first())
            if patient is None:
                raise _Refus("Patient introuvable ou hors de votre périmètre.")
        # TÂCHE 145, ÉTAPE 3 — LE NOM DE L'ACHETEUR EST FACULTATIF. Une vente
        # externe peut être validée sans nom ; le document affichera « — ».
        # Le nom reste repris du patient quand un dossier est sélectionné.
        acheteur_nom = (data.get('acheteur_nom') or '').strip()[:150]
        if not acheteur_nom and patient is not None:
            acheteur_nom = (patient.nom or '')[:150]

        # TÂCHE 148 — LE TAUX VIENT DE LA BASE, PAS DU NAVIGATEUR.
        # Le frontend affiche et envoie le taux courant ; le serveur ne le
        # reprend pas comme une vérité : un envoi forgé (ou une page restée
        # ouverte avant un changement de paramètre) appliquerait un taux qui
        # n'est plus celui de l'établissement. La conversion et les totaux
        # utilisent donc la MÊME valeur paramétrée que l'écran — la source
        # unique exigée. Le champ envoyé reste accepté pour la compatibilité,
        # mais il n'est plus lu.
        taux = _taux_pharmacie(request.user)

        # --- Lignes : articles et quantités SEULEMENT ----------------------
        lignes_soumises = data.get('lignes') or []
        if not isinstance(lignes_soumises, list) or not lignes_soumises:
            raise _Refus("Ajoutez au moins un médicament au panier.")

        produit_par_code = {p['article']: p for p in catalogue(request.user)}
        resolved, vus = [], set()
        from gestionstock.models import Lot
        for index, ligne in enumerate(lignes_soumises, start=1):
            ligne = ligne or {}
            code = (ligne.get('article') or '').strip()
            # Un même article PEUT revenir dans le panier s'il provient d'un
            # LOT différent (tâche 147) ; sans lot explicite, le doublon reste
            # refusé.
            lot_soumis = ligne.get('lot_id') or ligne.get('lot')
            try:
                lot_id = int(lot_soumis) if lot_soumis else None
            except (TypeError, ValueError):
                raise _Refus("Ligne %s : lot invalide." % index)
            cle_panier = (code, lot_id)
            if cle_panier in vus:
                raise _Refus("Le médicament « %s » figure deux fois pour le "
                             "même lot." % code)
            vus.add(cle_panier)
            produit = produit_par_code.get(code)
            if produit is None:
                raise _Refus("Ligne %s : médicament introuvable au catalogue."
                             % index)
            quantite = _nombre(ligne.get('quantite'), "La quantité")
            # Une vente se fait en EMBALLAGES ENTIERS : le stock est calculé en
            # unités entières par `getstockproduit`, une quantité fractionnaire
            # fausserait la déduction.
            if quantite != int(quantite):
                raise _Refus("La quantité doit être un nombre entier d'emballages.")

            # LOT EXPLICITE : il doit appartenir au produit/conditionnement de
            # la société, être non bloqué, non périmé et avoir assez de stock.
            if lot_id is not None:
                lots_qs = Lot.objects.filter(
                    id=lot_id, article_id=code,
                    emballage_id=produit['emballage'], bloque=False)
                if request.user.surcu_id:
                    lots_qs = lots_qs.filter(
                        Q(sirccussal_id=request.user.surcu_id)
                        | Q(sirccussal__isnull=True))
                lot = lots_qs.first()
                if lot is None:
                    raise _Refus("Ligne %s : lot introuvable ou hors de votre "
                                 "agence." % index)
                if lot.date_expiration and lot.date_expiration < timezone.localdate():
                    raise _Refus("Ligne %s : ce lot est périmé et ne peut pas "
                                 "être vendu." % index)
                if quantite > float(lot.quantite_disponible or 0):
                    raise _Refus("Ligne %s : le lot ne contient que %s "
                                 "unité(s) disponible(s)."
                                 % (index, lot.quantite_disponible))
            elif quantite > produit['stock']:
                raise _Refus("Stock insuffisant pour « %s » : %s disponible(s)."
                             % (produit['designation'], produit['stock']))
            prix_usd = produit['prix_usd']
            prix_cdf = produit['prix_cdf']
            if prix_usd <= 0 and prix_cdf <= 0:
                raise _Refus("Aucun prix de vente n'est configuré pour « %s »."
                             % produit['designation'])
            if prix_usd <= 0:
                prix_usd = prix_cdf / taux
            if prix_cdf <= 0:
                prix_cdf = prix_usd * taux
            resolved.append({
                'article': produit['article'],
                'emballage': produit['emballage'],
                'designation': produit['designation'][:150],
                'quantite': quantite,
                'prix_usd': round(prix_usd, 2),
                'prix_cdf': round(prix_cdf, 2),
                'prix_achat': produit['prix_achat'],
                'lot_id': lot_id,
                'sous_total_usd': round(prix_usd * quantite, 2),
                'sous_total_cdf': round(prix_cdf * quantite, 2),
            })

        total_usd = round(sum(l['sous_total_usd'] for l in resolved), 2)
        total_cdf = round(sum(l['sous_total_cdf'] for l in resolved), 2)

        # --- Paiement : INTÉGRAL, jamais de crédit ------------------------
        devise = (data.get('devise_paiement') or '').strip().upper()
        if devise not in ('CDF', 'USD'):
            raise _Refus("Choisissez la devise du paiement.")
        montant_paye = _nombre(data.get('montant_paye'), "Le montant payé")
        du = total_cdf if devise == 'CDF' else total_usd
        if montant_paye + 0.01 < du:
            raise _Refus("Le paiement doit être intégral : %.2f %s attendu."
                         % (du, devise))

        # --- Écriture atomique --------------------------------------------
        aujourdhui = timezone.localdate()
        ndate = int(aujourdhui.strftime('%Y%m%d'))
        lignes_finales = []
        try:
            with transaction.atomic():
                # Verrou stable sur les produits : deux ventes simultanées du
                # même article ne peuvent pas dépasser le stock.
                codes = sorted({l['article'] for l in resolved})
                list(Farticle.objects.select_for_update()
                     .filter(article__in=codes).order_by('article'))
                for ligne in resolved:
                    # Un lot explicite a déjà été contrôlé ; FEFO contrôle les
                    # autres lignes au moment de la sortie.
                    if ligne.get('lot_id'):
                        continue
                    # STOCK DE LA SUCCURSALE : une vente ne peut pas consommer
                    # le stock physique d'une autre succursale de la société.
                    stock = _stock_succursale(request.user, ligne['article'],
                                              ligne['emballage'])
                    if stock < ligne['quantite']:
                        raise _Refus("Stock insuffisant pour « %s » : %s "
                                     "disponible(s)."
                                     % (ligne['designation'], stock))

                annee = aujourdhui.year
                compteur, _cree = CompteurVenteExterne.objects.get_or_create(
                    annee=annee)
                compteur = CompteurVenteExterne.objects.select_for_update().get(
                    pk=compteur.pk)
                compteur.dernier += 1
                compteur.save(update_fields=['dernier'])
                reference = 'VEX/%s/%04d' % (annee, compteur.dernier)

                _ajustement_vente(request.user)
                vente = VenteExterne.objects.create(
                    reference=reference,
                    jeton=jeton,
                    patient=patient,
                    acheteur_nom=acheteur_nom,
                    taux=taux,
                    total_cdf=total_cdf,
                    total_usd=total_usd,
                    devise_paiement=devise,
                    montant_paye=montant_paye,
                    sirccussal=getattr(request.user, 'surcu', None),
                    user=request.user,
                )

                from .stock_lots import StockInsuffisant, sortir_stock_fefo
                for ligne in resolved:
                    try:
                        mouvements = sortir_stock_fefo(
                            ligne['article'], ligne['emballage'],
                            ligne['quantite'],
                            getattr(request.user, 'surcu_id', None),
                            'VTE', request.user,
                            lot_id=ligne.get('lot_id'),
                            extra={
                                'location_id': LOCATION_PHARMACIE,
                                'datemvt': aujourdhui,
                                'ndatemvt': ndate,
                                'document': ('VENTE EXTERNE ' + reference)[:50],
                                'reference': reference[:25],
                                'description': 'VENTE EXTERNE'[:100],
                                'destination': acheteur_nom[:50],
                                'prix_achat': ligne['prix_achat'],
                                'prix_vente': ligne['prix_usd'],
                                'prix_vente_reel': ligne['prix_usd'],
                                'prixvteunitusd': ligne['prix_usd'],
                                'prixvteunitcdf': ligne['prix_cdf'],
                                'prix_total_unitaire': ligne['prix_usd'],
                                'devise': 'USD',
                                'txchange': taux,
                            })
                    except StockInsuffisant as erreur:
                        raise _Refus(str(erreur))
                    mouvement = mouvements[0] if mouvements else None
                    lignes_finales.append(VenteExterneLigne(
                        vente=vente,
                        article_id=ligne['article'],
                        emballage_id=ligne['emballage'],
                        designation=ligne['designation'],
                        quantite=ligne['quantite'],
                        prix_unitaire_cdf=ligne['prix_cdf'],
                        prix_unitaire_usd=ligne['prix_usd'],
                        sous_total_cdf=ligne['sous_total_cdf'],
                        sous_total_usd=ligne['sous_total_usd'],
                        mouvement_sortie=mouvement,
                    ))
                VenteExterneLigne.objects.bulk_create(lignes_finales)
        except IntegrityError:
            # Course sur le jeton : la première soumission a gagné.
            deja = _ventes(request.user).filter(jeton=jeton).first()
            if deja is not None:
                return _reponse_vente(deja)
            raise

        return _reponse_vente(vente)

    except _Refus as refus_metier:
        return JsonResponse({'ok': False, 'error': str(refus_metier)}, status=400)


# ---------------------------------------------------------------------------
# Annulation
# ---------------------------------------------------------------------------

@never_cache
@login_required
def vente_externe_annuler(request, vente_id):
    """POST — annule une vente, avec motif obligatoire et mouvements correctifs."""
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Méthode non autorisée.'},
                            status=405)
    refus = _refus(request, json_reponse=True)
    if refus:
        return refus

    motif = (request.POST.get('motif') or '').strip()[:250]
    if not motif:
        return JsonResponse({'ok': False,
                             'error': "Le motif d'annulation est obligatoire."},
                            status=400)

    aujourdhui = timezone.localdate()
    ndate = int(aujourdhui.strftime('%Y%m%d'))

    try:
        with transaction.atomic():
            vente = (_ventes(request.user).select_for_update()
                     .filter(pk=vente_id).first())
            if vente is None:
                return JsonResponse({'ok': False, 'error': 'Vente introuvable.'},
                                    status=404)
            if vente.annulee:
                return JsonResponse({'ok': False,
                                     'error': 'Cette vente est déjà annulée.'},
                                    status=400)

            # TÂCHE 147 — LA RESTITUTION SE FAIT PAR LOT.
            # La vente est sortie en FEFO, donc une ligne peut avoir consommé
            # plusieurs lots. Rendre la quantité au lot d'origine (et non au
            # stock global) maintient l'égalité « somme des lots = stock
            # global » et la traçabilité : on sait de nouveau où est la
            # marchandise rendue.
            document_vente = ('VENTE EXTERNE ' + vente.reference)[:50]
            restitution_par_produit = {}
            for mouvement_vente in (Fmvts.objects
                                    .filter(ajustement_id='VTE',
                                            document=document_vente,
                                            lot__isnull=False)
                                    .select_related('lot')):
                quantite = float(mouvement_vente.qte_sortie or 0)
                if quantite <= 0:
                    continue
                lot = (Lot.objects.select_for_update()
                       .filter(pk=mouvement_vente.lot_id).first())
                if lot is not None:
                    lot.quantite_disponible = (float(lot.quantite_disponible or 0)
                                               + quantite)
                    lot.save(update_fields=['quantite_disponible', 'updated_at'])
                cle = (mouvement_vente.article_id, mouvement_vente.emballage_id)
                restitution_par_produit[cle] = (
                    restitution_par_produit.get(cle, 0.0) + quantite)
                Fmvts.objects.create(
                    location_id=LOCATION_PHARMACIE,
                    article_id=mouvement_vente.article_id,
                    emballage_id=mouvement_vente.emballage_id,
                    lot=lot,
                    qte_entree=quantite,
                    datemvt=aujourdhui,
                    ndatemvt=ndate,
                    ajustement_id='ENTD',
                    document=('ANNULATION VENTE EXTERNE '
                              + vente.reference)[:50],
                    reference=('ANN-' + vente.reference)[:25],
                    description='ANNULATION VENTE EXTERNE'[:100],
                    destination=vente.acheteur_nom[:50],
                    prix_achat=mouvement_vente.prix_achat,
                    devise='USD',
                    txchange=vente.taux,
                    codeuser_id=request.user.id,
                    user=request.user,
                    sirccussal_id=mouvement_vente.sirccussal_id,
                )

            for ligne in vente.lignes.all():
                # Complément SANS LOT pour une vente historique (antérieure à
                # la traçabilité par lot) ou pour une quantité non couverte.
                deja_rendu = restitution_par_produit.pop(
                    (ligne.article_id, ligne.emballage_id), 0.0)
                reste = float(ligne.quantite or 0) - deja_rendu
                if reste <= 0:
                    continue
                Fmvts.objects.create(
                    location_id=LOCATION_PHARMACIE,
                    article_id=ligne.article_id,
                    emballage_id=ligne.emballage_id,
                    qte_entree=reste,
                    datemvt=aujourdhui,
                    ndatemvt=ndate,
                    ajustement_id='ENTD',
                    document=('ANNULATION VENTE EXTERNE '
                              + vente.reference)[:50],
                    reference=('ANN-' + vente.reference)[:25],
                    description='ANNULATION VENTE EXTERNE'[:100],
                    destination=vente.acheteur_nom[:50],
                    prix_achat=ligne.prix_unitaire_usd,
                    devise='USD',
                    txchange=vente.taux,
                    codeuser_id=request.user.id,
                    user=request.user,
                    sirccussal=getattr(request.user, 'surcu', None),
                )

            vente.annulee = True
            vente.date_annulation = timezone.now()
            vente.annulee_par = request.user
            vente.motif_annulation = motif
            vente.save(update_fields=['annulee', 'date_annulation',
                                      'annulee_par', 'motif_annulation',
                                      'updated_at'])
    except IntegrityError as exc:
        return JsonResponse({'ok': False,
                             'error': "L'annulation a échoué : %s" % exc},
                            status=500)

    return JsonResponse({'ok': True,
                         'message': "La vente %s a été annulée."
                                    % vente.reference})


# ---------------------------------------------------------------------------
# Facture
# ---------------------------------------------------------------------------

@never_cache
@login_required
def vente_externe_facture(request, vente_id):
    """GET — la facture PDF, relue depuis la vente et ses lignes figées."""
    refus = _refus(request)
    if refus:
        return refus
    vente = get_object_or_404(_ventes(request.user), pk=vente_id)

    from .vente_externe_report import generer_facture_pdf
    try:
        pdf = generer_facture_pdf(vente)
    except Exception as exc:  # message visible, jamais une page blanche
        return HttpResponse("La génération de la facture a échoué : %s" % exc,
                            status=500)

    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = (
        'inline; filename="facture_%s.pdf"'
        % vente.reference.replace('/', '_'))
    return response
