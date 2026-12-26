# -*- coding: utf-8 -*-
"""STATISTIQUES DU TABLEAU DE BORD PHARMACIE (tâche 128).

SOURCE UNIQUE de tous les chiffres et de toutes les listes détaillées : la
carte et le détail appellent les MÊMES fonctions, le nombre affiché ne peut
donc pas contredire la liste ouverte au clic.

RÈGLES DE CALCUL :

  * LE STOCK EST LE STOCK RÉEL, calculé par `getstockproduit` à partir de TOUS
    les mouvements validés (entrées moins sorties). Aucune colonne de stock
    n'est maintenue en parallèle.
  * Seuils : `Farticle.qte_stock_minimal`. Une fiche sans seuil (`NULL` ou 0)
    n'a pas d'alerte ; un stock nul est une RUPTURE, même avec un seuil.
  * Péremptions : lues sur les LOTS (mouvements d'entrée portant une
    `date_expiration`), jamais sur la fiche produit. Un lot périmé n'est PAS
    une rupture de stock : les deux indicateurs restent distincts.
  * Mouvements : `ndatemvt` (AAAAMMJJ) porte la date d'opération. Les entrées
    et les sorties utilisent les mêmes types que `getstockproduit`, pour que
    le tableau de bord et le stock ne divergent jamais.
  * Prescriptions : regroupées par CODE (une ordonnance), avec les quantités
    prescrite, délivrée et restante de toutes ses lignes.
  * Commandes : validées, avec le total commandé et le total déjà livré.
"""
from datetime import timedelta

from django.db.models import Q, Sum
from django.utils import timezone

from gestionstock.models import (Farticle, Fcommande, Fdetcde, Flocation,
                                 Fmvts, etatbesoin)
from parametrage.models import succursales_accessibles

from .models import VenteExterne

LOCATION = 'PHARMACIE'

# MÊME VALEUR DE SECOURS QUE LE CIRCUIT DES VENTES EXTERNES. Elle n'est jamais
# écrite en base : elle sert seulement quand ni la société ni le poste n'ont de
# taux configuré.
TAUX_CHANGE_SECOURS = 2300.0

# Mêmes listes que `getstockproduit` : le stock et les statistiques comptent
# exactement les mêmes mouvements.
TYPES_ENTREE = ('ACH', 'PAT', 'ENTD', 'TRFR', 'INV')
TYPES_SORTIE = ('VTE', 'TRTO', 'FACT', 'DECL', 'INV', 'CONS')

# Libellés lisibles des types de mouvement, pour les listes détaillées.
LIBELLES_MOUVEMENTS = {
    'ACH': 'Achat (commande)',
    'ENTD': 'Entrée directe',
    'TRFR': 'Transfert entrant',
    'INV': 'Inventaire',
    'VTE': 'Vente',
    'TRTO': 'Transfert sortant',
    'FACT': 'Facturation',
    'DECL': 'Déclassement',
}


# ---------------------------------------------------------------------------
# Périmètre
# ---------------------------------------------------------------------------

def _filtre_societe(qs, user):
    """Périmètre de la PHARMACIE : la SOCIÉTÉ entière, pas une seule succursale.

    Une prescription faite en A2 doit être visible par la Pharmacie de A1 quand
    A1 et A2 appartiennent à la même société (tâche 145, étape 2). Les données
    antérieures sans succursale restent visibles, comme partout ailleurs.
    """
    if getattr(user, 'surcu_id', None):
        return qs.filter(
            Q(sirccussal__in=succursales_accessibles(user))
            | Q(sirccussal__isnull=True))
    return qs


def _filtre_branche(qs, user):
    """Stock PHYSIQUE de la succursale : les quantités ne se fusionnent pas."""
    surcu = getattr(user, 'surcu_id', None)
    if surcu:
        return qs.filter(Q(sirccussal_id=surcu) | Q(sirccussal__isnull=True))
    return qs


def _mouvements(user):
    # Le stock reste celui de la succursale qui le détient (tâche 145, §2.C).
    return _filtre_branche(
        Fmvts.objects.filter(location_id=LOCATION), user)


def _produits(user):
    # Le tableau de bord de stock décrit le stock PHYSIQUE de la succursale.
    return _filtre_branche(
        Farticle.objects.filter(LOCATION_id=LOCATION), user)


def _besoins(user):
    # Les PRESCRIPTIONS sont partagées dans la société (étape 2.B).
    return _filtre_societe(
        etatbesoin.objects.filter(locationfour_id=LOCATION), user)


def _commandes(user):
    return _filtre_societe(
        Fcommande.objects.filter(validation=True), user)


def _jour_et_mois():
    aujourdhui = timezone.localdate()
    return (aujourdhui,
            int(aujourdhui.strftime('%Y%m%d')),
            int(aujourdhui.strftime('%Y%m01')),
            int(aujourdhui.strftime('%Y%m99')))


def _somme(qs, champ):
    return float(qs.aggregate(total=Sum(champ))['total'] or 0)


def taux_change_pharmacie(user):
    """Taux CDF pour 1 USD, dans l'ordre : société, poste, valeur de secours.

    SOURCE UNIQUE, partagée avec `views_vente_externe._taux_pharmacie`, pour
    que le dashboard, les ventes et les rapports affichent le même taux.
    """
    societe = getattr(getattr(user, 'surcu', None), 'societe', None)
    if societe is not None:
        try:
            taux = float(societe.taux_change or 0)
        except (TypeError, ValueError):
            taux = 0
        if taux > 0:
            return taux
    lieu = Flocation.objects.filter(location=LOCATION).first()
    if lieu is not None:
        try:
            taux = float(lieu.txchange or 0)
        except (TypeError, ValueError):
            taux = 0
        if taux > 0:
            return taux
    return TAUX_CHANGE_SECOURS


def _ventes_internes(user):
    """Lignes d'ordonnance réellement délivrées, périmètre société."""
    qs = etatbesoin.objects.filter(locationfour_id=LOCATION, qteliv__gt=0)
    if getattr(user, 'surcu_id', None):
        qs = qs.filter(
            Q(sirccussal__in=succursales_accessibles(user))
            | Q(sirccussal__isnull=True))
    return qs


def _ventes_externes(user):
    """Documents de vente externe validés et NON annulés, périmètre société."""
    qs = VenteExterne.objects.filter(annulee=False)
    if getattr(user, 'surcu_id', None):
        qs = qs.filter(
            Q(sirccussal__in=succursales_accessibles(user))
            | Q(sirccussal__isnull=True))
    return qs


def _prix_vente(article, taux):
    """Prix de vente USD/CDF cohérents, avec conversion de la devise absente."""
    usd = float(getattr(article, 'prix_vente', 0) or 0)
    cdf = float(getattr(article, 'prix_vente_cdf', 0) or 0)
    if usd <= 0 and cdf > 0 and taux > 0:
        usd = cdf / taux
    elif cdf <= 0 and usd > 0 and taux > 0:
        cdf = usd * taux
    return usd, cdf


def lignes_ventes_internes(user, debut=None, fin=None):
    """Lignes d'ordonnance délivrées, avec les prix de vente réellement figés.

    `etatbesoin` ne stocke pas le prix : on lit celui de l'article, en
    complétant la devise absente par le taux configuré. Une ligne = une
    délivrance réelle, jamais une prescription non servie.
    """
    qs = (_ventes_internes(user)
          .select_related('article', 'patient')
          .order_by('-dateop', '-id'))
    if debut is not None:
        qs = qs.filter(dateop__gte=debut)
    if fin is not None:
        qs = qs.filter(dateop__lte=fin)
    taux = taux_change_pharmacie(user)
    lignes = []
    for ligne in qs:
        qte = float(ligne.qteliv or 0)
        if qte <= 0:
            continue
        usd, cdf = _prix_vente(ligne.article, taux)
        lignes.append({
            'date': ligne.dateop.strftime('%d/%m/%Y') if ligne.dateop else '—',
            'code': ligne.code or '',
            'patient': ligne.patient.nom if ligne.patient else '—',
            'article': (ligne.article.designation
                        if ligne.article else '—'),
            'quantite': qte,
            'prix_vente_usd': round(usd, 2),
            'prix_vente_cdf': round(cdf, 2),
            'total_usd': round(qte * usd, 2),
            'total_cdf': round(qte * cdf, 2),
        })
    return lignes


def lignes_ventes_externes(user, debut=None, fin=None):
    """Documents de vente externe non annulés, avec leurs totaux figés."""
    qs = (_ventes_externes(user)
          .select_related('patient')
          .order_by('-created_at', '-id'))
    if debut is not None:
        qs = qs.filter(created_at__date__gte=debut)
    if fin is not None:
        qs = qs.filter(created_at__date__lte=fin)
    lignes = []
    for vente in qs:
        lignes.append({
            'date': (timezone.localtime(vente.created_at).strftime('%d/%m/%Y')
                     if vente.created_at else '—'),
            'reference': vente.reference or '',
            'patient': (vente.patient.nom if vente.patient
                        else vente.acheteur_nom or '—'),
            'total_usd': round(float(vente.total_usd or 0), 2),
            'total_cdf': round(float(vente.total_cdf or 0), 2),
            'devise': vente.devise_paiement or '—',
        })
    return lignes


# ---------------------------------------------------------------------------
# État du stock
# ---------------------------------------------------------------------------

def _stock(article):
    """Le stock RÉEL du produit, par emballage principal."""
    from .views import getstockproduit
    emballage = article.emballagee
    if emballage is None:
        return 0
    return getstockproduit(LOCATION, article.article, emballage.emballage)


def _statut(stock, seuil):
    """DISPONIBLE / ALERTE / RUPTURE — partition stricte des produits.

    Un stock nul est une RUPTURE, quel que soit le seuil. Une alerte exige un
    seuil POSITIF et un stock compris entre 1 et ce seuil : sans seuil
    configuré, aucun produit n'est artificiellement « en alerte ».
    """
    if stock <= 0:
        return 'RUPTURE'
    if seuil > 0 and stock <= seuil:
        return 'ALERTE'
    return 'DISPONIBLE'


def articles_stock(user):
    """Une ligne par produit du catalogue pharmacie, avec son stock et son état.

    TÂCHE 131 — LE STOCK EST CALCULÉ EN MASSE, PAS PRODUIT PAR PRODUIT.

    L'accueil principal affiche ces indicateurs à chaque ouverture. Appeler
    `getstockproduit` pour chaque article ferait plusieurs requêtes d'agrégat
    PAR PRODUIT — des milliers pour un catalogue réel. Deux agrégations
    groupées (entrées et sorties par article + emballage) donnent le même
    résultat : emballage principal (`emballagee`), location PHARMACIE, mêmes
    types de mouvement, et surtout le périmètre de LA SUCCURSALE — le stock
    physique ne se cumule pas entre agences.
    """
    catalogue = list(_produits(user).order_by('designation'))
    if not catalogue:
        return []

    # STOCK PHYSIQUE DE LA SUCCURSALE, pas la somme de toutes les agences.
    # Le catalogue est commun à la société, mais les quantités ne le sont pas :
    # utiliser `Fmvts.objects.filter(location=...)` sans filtre de branche
    # faisait afficher le stock cumulé de toutes les succursales sur la fiche
    # d'une seule. `_mouvements(user)` applique le même périmètre que la
    # dispensation et les ventes externes (`_filtre_branche`).
    mouvements = _mouvements(user)
    entrees = {(article_id, emballage_id): float(total or 0)
               for article_id, emballage_id, total in
               (mouvements.filter(ajustement_id__in=TYPES_ENTREE)
                .values_list('article_id', 'emballage_id')
                .annotate(total=Sum('qte_entree')))}
    sorties = {(article_id, emballage_id): float(total or 0)
               for article_id, emballage_id, total in
               (mouvements.filter(ajustement_id__in=TYPES_SORTIE)
                .values_list('article_id', 'emballage_id')
                .annotate(total=Sum('qte_sortie')))}

    taux = taux_change_pharmacie(user)
    lignes = []
    for article in catalogue:
        emballage = article.emballagee_id
        stock = 0
        if emballage:
            cle = (article.article, emballage)
            stock = int(entrees.get(cle, 0) - sorties.get(cle, 0))
        seuil = float(article.qte_stock_minimal or 0)
        prix = float(article.prix_achat or 0)
        prix_achat_cdf = float(article.prix_achat_cdf or 0)
        # PRIX D'ACHAT MANQUANT EN USD : on reprend la contre-valeur CDF au
        # taux configuré. C'est déjà la règle des ventes externes, et cela
        # évite de valoriser à 0 un produit dont seul le prix CDF est saisi.
        if prix <= 0 and prix_achat_cdf > 0 and taux > 0:
            prix = prix_achat_cdf / taux
        prix_vente_usd = float(article.prix_vente or 0)
        prix_vente_cdf = float(article.prix_vente_cdf or 0)
        # COHÉRENCE CDF/USD : les deux colonnes doivent décrire le même prix.
        # Si une seule est renseignée, l'autre est sa contre-valeur au taux
        # configuré — jamais 0 par simple absence de saisie.
        if prix_vente_usd <= 0 and prix_vente_cdf > 0 and taux > 0:
            prix_vente_usd = prix_vente_cdf / taux
        elif prix_vente_cdf <= 0 and prix_vente_usd > 0 and taux > 0:
            prix_vente_cdf = prix_vente_usd * taux
        lignes.append({
            'article': article.article,
            'designation': article.designation or '',
            'stock': stock,
            'seuil': seuil,
            'statut': _statut(stock, seuil),
            'prix_achat': prix,
            'valeur': round(stock * prix, 2),
            # PRIX ET VALEUR DE VENTE — même stock que le chiffre de la carte,
            # donc la valeur affichée ne peut pas contredire la quantité.
            'prix_vente_usd': prix_vente_usd,
            'prix_vente_cdf': prix_vente_cdf,
            'valeur_vente_usd': round(stock * prix_vente_usd, 2),
            'valeur_vente_cdf': round(stock * prix_vente_cdf, 2),
        })
    return lignes


# ---------------------------------------------------------------------------
# Prescriptions (ordonnances) regroupées par code
# ---------------------------------------------------------------------------

def prescriptions(user):
    """Une ligne par ORDONNANCE, avec ses quantités agrégées.

    Statuts :
      * EN_ATTENTE  — aucune quantité délivrée ;
      * PARTIELLE   — une partie seulement est délivrée ;
      * ENTIERE     — tout est délivré (ou lignes marquées soldées).
    """
    par_code = {}
    for ligne in _besoins(user).values('code', 'patient__nom', 'qte',
                                       'qteliv', 'etat'):
        code = ligne['code'] or ''
        entree = par_code.setdefault(code, {
            'code': code,
            'patient': ligne['patient__nom'] or '',
            'qte': 0.0,
            'qteliv': 0.0,
        })
        entree['qte'] += float(ligne['qte'] or 0)
        # `etat=True` vaut livraison complète de la ligne : le stock restant
        # n'est alors plus à servir, même si la quantité est incohérente.
        entree['qteliv'] += (float(ligne['qte'] or 0) if ligne['etat']
                             else float(ligne['qteliv'] or 0))

    lignes = []
    for entree in par_code.values():
        reste = max(0.0, entree['qte'] - entree['qteliv'])
        if entree['qteliv'] <= 0:
            statut = 'EN_ATTENTE'
        elif reste > 0:
            statut = 'PARTIELLE'
        else:
            statut = 'ENTIERE'
        entree.update({'reste': round(reste, 2),
                       'qteliv': round(entree['qteliv'], 2),
                       'qte': round(entree['qte'], 2),
                       'statut': statut})
        lignes.append(entree)
    return lignes


# ---------------------------------------------------------------------------
# Commandes / approvisionnements
# ---------------------------------------------------------------------------

def commandes(user):
    """Une ligne par commande VALIDÉE, avec son avancement de réception."""
    lignes = []
    for bon in _commandes(user).order_by('-created_at'):
        details = list(Fdetcde.objects
                       .filter(commande=bon)
                       .values_list('quantite', 'qte_livree'))
        commande_qte = sum(float(q or 0) for q, _ in details)
        recu = sum(float(l or 0) for _, l in details)
        if bon.cloture or (details and recu >= commande_qte):
            statut = 'ENTIERE'
        elif recu <= 0:
            statut = 'ATTENTE'
        else:
            statut = 'PARTIELLE'
        lignes.append({
            'commande': bon.commande,
            'fournisseur': bon.tiers.nompostnom if bon.tiers else '',
            'date': str(bon.datejour or ''),
            'qte': round(commande_qte, 2),
            'recu': round(recu, 2),
            'reste': round(max(0.0, commande_qte - recu), 2),
            'statut': statut,
        })
    return lignes


# ---------------------------------------------------------------------------
# Indicateurs
# ---------------------------------------------------------------------------

def indicateurs(user):
    """Tous les chiffres du tableau de bord, dans un seul dictionnaire."""
    aujourdhui, jour, mois_debut, mois_fin = _jour_et_mois()
    mvts = _mouvements(user)
    entrees = mvts.filter(ajustement_id__in=TYPES_ENTREE)
    sorties = mvts.filter(ajustement_id__in=TYPES_SORTIE)

    stocks = articles_stock(user)
    dispo = [a for a in stocks if a['statut'] == 'DISPONIBLE']
    alerte = [a for a in stocks if a['statut'] == 'ALERTE']
    rupture = [a for a in stocks if a['statut'] == 'RUPTURE']

    ent_jour = entrees.filter(ndatemvt=jour)
    sort_jour = sorties.filter(ndatemvt=jour)
    ent_mois = entrees.filter(ndatemvt__gte=mois_debut,
                              ndatemvt__lte=mois_fin)
    sort_mois = sorties.filter(ndatemvt__gte=mois_debut,
                               ndatemvt__lte=mois_fin)

    lots = entrees.filter(date_expiration__isnull=False)
    date_30 = aujourdhui + timedelta(days=30)
    date_60 = aujourdhui + timedelta(days=60)
    exp_30 = lots.filter(date_expiration__gt=aujourdhui,
                         date_expiration__lte=date_30)
    exp_60 = lots.filter(date_expiration__gt=aujourdhui,
                         date_expiration__lte=date_60)
    perimes = lots.filter(date_expiration__lt=aujourdhui)

    ordonnances = prescriptions(user)
    bons = commandes(user)

    # MONTANT DES APPROVISIONNEMENTS DU MOIS : valeur des entrées d'achat
    # réellement reçues ce mois-ci (quantité × prix d'achat figé au mouvement).
    achats_mois = ent_mois.filter(ajustement_id='ACH')
    montant_mois = sum(
        float(q or 0) * float(p or 0)
        for q, p in achats_mois.values_list('qte_entree', 'prix_achat'))

    # VENTES — mêmes sources que les rapports : lignes d'ordonnance délivrées
    # (internes) et documents `VenteExterne` non annulés (externes). Quatre
    # agrégats conditionnels par source, donc aucune double comptabilisation
    # entre les deux circuits.
    debut_mois = aujourdhui.replace(day=1)
    lignes_internes_jour = lignes_ventes_internes(user, aujourdhui, aujourdhui)
    lignes_internes_mois = lignes_ventes_internes(user, debut_mois, aujourdhui)
    internes = {
        'jour_usd': sum(l['total_usd'] for l in lignes_internes_jour),
        'jour_cdf': sum(l['total_cdf'] for l in lignes_internes_jour),
        'mois_usd': sum(l['total_usd'] for l in lignes_internes_mois),
        'mois_cdf': sum(l['total_cdf'] for l in lignes_internes_mois),
    }
    externes = _ventes_externes(user).aggregate(
        jour_usd=Sum('total_usd', filter=Q(created_at__date=aujourdhui)),
        jour_cdf=Sum('total_cdf', filter=Q(created_at__date=aujourdhui)),
        mois_usd=Sum('total_usd', filter=Q(
            created_at__date__gte=debut_mois,
            created_at__date__lte=aujourdhui)),
        mois_cdf=Sum('total_cdf', filter=Q(
            created_at__date__gte=debut_mois,
            created_at__date__lte=aujourdhui)),
    )
    taux = taux_change_pharmacie(user)
    stock_valeur = round(sum(a['valeur'] for a in stocks), 2)

    return {
        # État du stock
        'stock_total': len(stocks),
        'stock_disponibles': len(dispo),
        'stock_alerte': len(alerte),
        'stock_rupture': len(rupture),
        'stock_valeur': stock_valeur,
        'stock_valeur_cdf': round(stock_valeur * taux, 2),
        'taux_change': taux,
        # Valeur de vente du même stock, tenue en DEUX devises distinctes :
        # aucune somme ne mélange CDF et USD.
        'stock_valeur_vente_usd': round(
            sum(a['valeur_vente_usd'] for a in stocks), 2),
        'stock_valeur_vente_cdf': round(
            sum(a['valeur_vente_cdf'] for a in stocks), 2),
        # Ventes internes / externes, jour et mois, CDF et USD séparés.
        'ventes_internes_jour_usd': round(float(internes['jour_usd'] or 0), 2),
        'ventes_internes_jour_cdf': round(float(internes['jour_cdf'] or 0), 2),
        'ventes_internes_mois_usd': round(float(internes['mois_usd'] or 0), 2),
        'ventes_internes_mois_cdf': round(float(internes['mois_cdf'] or 0), 2),
        'ventes_externes_jour_usd': round(float(externes['jour_usd'] or 0), 2),
        'ventes_externes_jour_cdf': round(float(externes['jour_cdf'] or 0), 2),
        'ventes_externes_mois_usd': round(float(externes['mois_usd'] or 0), 2),
        'ventes_externes_mois_cdf': round(float(externes['mois_cdf'] or 0), 2),
        # Mouvements
        'mvt_entrees_jour': _somme(ent_jour, 'qte_entree'),
        'mvt_sorties_jour': _somme(sort_jour, 'qte_sortie'),
        'mvt_entrees_mois': _somme(ent_mois, 'qte_entree'),
        'mvt_sorties_mois': _somme(sort_mois, 'qte_sortie'),
        'mvt_entrees_commande': _somme(
            ent_mois.filter(ajustement_id='ACH'), 'qte_entree'),
        'mvt_entrees_directes': _somme(
            ent_mois.filter(ajustement_id='ENTD'), 'qte_entree'),
        # Péremptions (lots)
        'exp_30': exp_30.count(),
        'exp_60': exp_60.count(),
        'exp_perimes': perimes.count(),
        # Prescriptions
        'ord_attente': sum(1 for o in ordonnances
                           if o['statut'] == 'EN_ATTENTE'),
        'ord_partielle': sum(1 for o in ordonnances
                             if o['statut'] == 'PARTIELLE'),
        'ord_entiere': sum(1 for o in ordonnances
                           if o['statut'] == 'ENTIERE'),
        'ord_restant': round(sum(o['reste'] for o in ordonnances), 2),
        # Approvisionnements
        'cmd_attente': sum(1 for b in bons if b['statut'] == 'ATTENTE'),
        'cmd_partielle': sum(1 for b in bons if b['statut'] == 'PARTIELLE'),
        'cmd_entiere': sum(1 for b in bons if b['statut'] == 'ENTIERE'),
        'cmd_montant_mois': round(montant_mois, 2),
    }


# ---------------------------------------------------------------------------
# Graphiques
# ---------------------------------------------------------------------------

def serie_mouvements(user, jours=30):
    """Entrées et sorties par jour sur les `jours` derniers jours."""
    from datetime import datetime

    aujourdhui = timezone.localdate()
    debut = aujourdhui - timedelta(days=jours - 1)
    ndebut = int(debut.strftime('%Y%m%d'))
    nfin = int(aujourdhui.strftime('%Y%m%d'))
    mvts = _mouvements(user).filter(ndatemvt__gte=ndebut,
                                    ndatemvt__lte=nfin)

    entrees = {int(d): float(q or 0) for d, q in
               mvts.filter(ajustement_id__in=TYPES_ENTREE)
               .values_list('ndatemvt')
               .annotate(t=Sum('qte_entree'))}
    sorties = {int(d): float(q or 0) for d, q in
               mvts.filter(ajustement_id__in=TYPES_SORTIE)
               .values_list('ndatemvt')
               .annotate(t=Sum('qte_sortie'))}

    labels, entrees_series, sorties_series = [], [], []
    for decalage in range(jours):
        date = debut + timedelta(days=decalage)
        cle = int(date.strftime('%Y%m%d'))
        labels.append(date.strftime('%d/%m'))
        entrees_series.append(entrees.get(cle, 0))
        sorties_series.append(sorties.get(cle, 0))
    return {'labels': labels, 'entrees': entrees_series,
            'sorties': sorties_series}


def repartition_stock(user):
    stocks = articles_stock(user)
    return {
        'disponibles': sum(1 for a in stocks
                           if a['statut'] == 'DISPONIBLE'),
        'alerte': sum(1 for a in stocks if a['statut'] == 'ALERTE'),
        'rupture': sum(1 for a in stocks if a['statut'] == 'RUPTURE'),
    }


# ---------------------------------------------------------------------------
# Listes détaillées — EXACTEMENT le périmètre du chiffre correspondant
# ---------------------------------------------------------------------------

def _lignes_mouvement(qs, champ, date_min=None, date_max=None,
                      ajustement=None):
    lignes = qs
    if date_min is not None:
        lignes = lignes.filter(ndatemvt__gte=date_min)
    if date_max is not None:
        lignes = lignes.filter(ndatemvt__lte=date_max)
    if ajustement is not None:
        lignes = lignes.filter(ajustement_id=ajustement)
    resultat = []
    for mvt in (lignes.select_related('article', 'codeuser')
                .order_by('-ndatemvt', '-mvt')):
        quantite = float(getattr(mvt, champ) or 0)
        prix = float(mvt.prix_achat or 0)
        resultat.append({
            'date': mvt.datemvt or '',
            'type': LIBELLES_MOUVEMENTS.get(mvt.ajustement_id,
                                            mvt.ajustement_id or ''),
            'article': mvt.article.designation if mvt.article else '',
            'lot': mvt.numero_lot or '',
            'expiration': (mvt.date_expiration.strftime('%d/%m/%Y')
                           if mvt.date_expiration else ''),
            'quantite': round(quantite, 2),
            # PRIX ET VALEUR : nécessaires au détail du montant des
            # approvisionnements ; inoffensifs pour les autres listes.
            'prix_achat': round(prix, 2),
            'valeur': round(quantite * prix, 2),
            'document': mvt.document or '',
            'utilisateur': (mvt.codeuser.nom_affiche
                            if mvt.codeuser else ''),
        })
    return resultat


def _lignes_stock(user, statut=None):
    resultat = []
    for a in articles_stock(user):
        if statut and a['statut'] != statut:
            continue
        resultat.append({
            'article': a['article'],
            'designation': a['designation'],
            'stock': a['stock'],
            'seuil': a['seuil'],
            'statut': a['statut'],
            'prix_achat': a['prix_achat'],
            'valeur': a['valeur'],
            'prix_vente_usd': a['prix_vente_usd'],
            'prix_vente_cdf': a['prix_vente_cdf'],
            'valeur_vente_usd': a['valeur_vente_usd'],
            'valeur_vente_cdf': a['valeur_vente_cdf'],
        })
    return resultat


def _lignes_lots(user, debut=None, fin=None, perimes=False):
    aujourdhui = timezone.localdate()
    lots = (_mouvements(user)
            .filter(ajustement_id__in=TYPES_ENTREE,
                    date_expiration__isnull=False))
    if perimes:
        lots = lots.filter(date_expiration__lt=aujourdhui)
    else:
        lots = lots.filter(date_expiration__gt=aujourdhui)
        if debut is not None:
            lots = lots.filter(date_expiration__gte=debut)
        if fin is not None:
            lots = lots.filter(date_expiration__lte=fin)
    resultat = []
    for mvt in lots.select_related('article', 'codeuser').order_by(
            'date_expiration'):
        resultat.append({
            'expiration': mvt.date_expiration.strftime('%d/%m/%Y'),
            'article': mvt.article.designation if mvt.article else '',
            'lot': mvt.numero_lot or '',
            'quantite': round(float(mvt.qte_entree or 0), 2),
            'reception': (mvt.date_reception.strftime('%d/%m/%Y')
                          if mvt.date_reception else ''),
            'document': mvt.document or '',
        })
    return resultat


def lignes_detail(cle, user):
    """La liste détaillée d'un indicateur, ou `[]` pour une clé inconnue."""
    aujourdhui, jour, mois_debut, mois_fin = _jour_et_mois()
    mvts = _mouvements(user)
    entrees = mvts.filter(ajustement_id__in=TYPES_ENTREE)
    sorties = mvts.filter(ajustement_id__in=TYPES_SORTIE)

    if cle == 'stock_total':
        return _lignes_stock(user)
    if cle == 'stock_disponibles':
        return _lignes_stock(user, 'DISPONIBLE')
    if cle == 'stock_alerte':
        return _lignes_stock(user, 'ALERTE')
    if cle == 'stock_rupture':
        return _lignes_stock(user, 'RUPTURE')
    if cle == 'stock_valeur':
        return _lignes_stock(user)
    if cle == 'stock_vente':
        # Même liste, ouverte depuis la carte « Valeur de vente du stock ».
        return _lignes_stock(user)
    debut_mois = aujourdhui.replace(day=1)
    if cle == 'ventes_internes_jour':
        return lignes_ventes_internes(user, aujourdhui, aujourdhui)
    if cle == 'ventes_internes_mois':
        return lignes_ventes_internes(user, debut_mois, aujourdhui)
    if cle == 'ventes_externes_jour':
        return lignes_ventes_externes(user, aujourdhui, aujourdhui)
    if cle == 'ventes_externes_mois':
        return lignes_ventes_externes(user, debut_mois, aujourdhui)
    if cle == 'mvt_entrees_jour':
        return _lignes_mouvement(entrees, 'qte_entree', jour, jour)
    if cle == 'mvt_sorties_jour':
        return _lignes_mouvement(sorties, 'qte_sortie', jour, jour)
    if cle == 'mvt_entrees_mois':
        return _lignes_mouvement(entrees, 'qte_entree',
                                 mois_debut, mois_fin)
    if cle == 'mvt_sorties_mois':
        return _lignes_mouvement(sorties, 'qte_sortie',
                                 mois_debut, mois_fin)
    if cle == 'mvt_entrees_commande':
        return _lignes_mouvement(entrees, 'qte_entree',
                                 mois_debut, mois_fin, 'ACH')
    if cle == 'mvt_entrees_directes':
        return _lignes_mouvement(entrees, 'qte_entree',
                                 mois_debut, mois_fin, 'ENTD')
    if cle == 'exp_30':
        return _lignes_lots(user, aujourdhui,
                            aujourdhui + timedelta(days=30))
    if cle == 'exp_60':
        return _lignes_lots(user, aujourdhui,
                            aujourdhui + timedelta(days=60))
    if cle == 'exp_perimes':
        return _lignes_lots(user, perimes=True)
    if cle == 'ord_attente':
        return [o for o in prescriptions(user) if o['statut'] == 'EN_ATTENTE']
    if cle == 'ord_partielle':
        return [o for o in prescriptions(user) if o['statut'] == 'PARTIELLE']
    if cle == 'ord_entiere':
        return [o for o in prescriptions(user) if o['statut'] == 'ENTIERE']
    if cle == 'ord_restant':
        return [o for o in prescriptions(user) if o['reste'] > 0]
    if cle == 'cmd_attente':
        return [b for b in commandes(user) if b['statut'] == 'ATTENTE']
    if cle == 'cmd_partielle':
        return [b for b in commandes(user) if b['statut'] == 'PARTIELLE']
    if cle == 'cmd_entiere':
        return [b for b in commandes(user) if b['statut'] == 'ENTIERE']
    if cle == 'cmd_montant_mois':
        # Le détail d'un MONTANT, ce sont les entrées d'achat du mois qui le
        # composent : la quantité et le prix d'achat sont dans les lignes.
        return _lignes_mouvement(entrees, 'qte_entree',
                                 mois_debut, mois_fin, 'ACH')
    return []


def contexte_tableau_bord(user):
    return {
        'indicateurs': indicateurs(user),
        'serie_30': serie_mouvements(user, 30),
        'serie_7': serie_mouvements(user, 7),
        'repartition': repartition_stock(user),
    }
