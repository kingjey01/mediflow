# -*- coding: utf-8 -*-
"""MÉCANISME CENTRAL DES LOTS ET DES SORTIES FEFO.

Ce module est la SEULE implémentation de la règle « First Expired, First Out ».
Tous les circuits de sortie de la pharmacie l'appellent :

  * ventes externes (et le panier de la liste des lots) ;
  * délivrances de prescriptions (le `TRTO` de la pharmacie) ;
  * sorties de consommables de la prise en charge, après validation.

Une sortie répartie sur plusieurs lots produit PLUSIEURS lignes `Fmvts`, une
par lot : c'est ce qui rend la traçabilité complète. Le stock global reste la
somme des mouvements, et la somme des lots doit lui être égale.
"""
from datetime import date, datetime

from django.db import transaction
from django.db.models import F, Q, Sum
from django.utils import timezone
from django.utils.dateparse import parse_date

from gestionstock.models import Fmvts, Lot


# Types de mouvements, alignés sur le stock global (mêmes listes que les
# statistiques de la pharmacie).
TYPES_ENTREE = ('ACH', 'PAT', 'TRFR', 'INV', 'ENTD')
TYPES_SORTIE = ('VTE', 'TRTO', 'FACT', 'DECL', 'INV', 'CONS')


class StockInsuffisant(Exception):
    """La quantité demandée dépasse le stock réellement disponible."""


def _date_operation(mouvement):
    """Date effective de l'entrée, sans jamais en inventer une."""
    if mouvement.date_reception:
        return mouvement.date_reception
    brut = mouvement.datemvt
    if isinstance(brut, datetime):
        return brut.date()
    if isinstance(brut, date):
        return brut
    if brut:
        return parse_date(str(brut)[:10])
    return None


def creer_lot_pour_entree(mouvement):
    """Crée le LOT d'une entrée `Fmvts` et le lui rattache.

    Une entrée physique = un lot distinct. Deux réceptions du même produit,
    même sans numéro de lot, restent deux lots séparés : les regrouper
    effacerait leur date d'opération et leur quantité propre.
    """
    if (mouvement is None or not mouvement.article_id
            or not mouvement.qte_entree or float(mouvement.qte_entree) <= 0):
        return None
    if mouvement.lot_id:
        return mouvement.lot

    # INSTANTANÉ FINANCIER : les prix de CETTE entrée, jamais les prix courants
    # d'une entrée ultérieure. Les champs du mouvement sont prioritaires ; le
    # référentiel ne sert que de repli quand l'entrée n'a pas transporté de prix.
    article = mouvement.article
    taux = mouvement.txchange
    if not taux and mouvement.sirccussal and mouvement.sirccussal.societe:
        taux = mouvement.sirccussal.societe.taux_change
    if not taux:
        from gestionstock.models import Flocation
        taux = Flocation.objects.filter(
            location='PHARMACIE').values_list('txchange', flat=True).first()
    try:
        taux = float(taux) if taux else None
    except (TypeError, ValueError):
        taux = None
    indice = None
    if mouvement.sirccussal and mouvement.sirccussal.societe:
        indice = mouvement.sirccussal.societe.indice_vente_produits
    try:
        indice = float(indice) if indice else 1.0
    except (TypeError, ValueError):
        indice = 1.0

    prix_achat_usd = mouvement.prix_achat
    if prix_achat_usd is None and article is not None:
        prix_achat_usd = article.prix_achat
    prix_achat_cdf = getattr(mouvement, 'prix_achat_cdf', None)
    if not prix_achat_cdf and prix_achat_usd and taux:
        prix_achat_cdf = float(prix_achat_usd) * taux
    if not prix_achat_cdf and article is not None:
        prix_achat_cdf = article.prix_achat_cdf
    if not prix_achat_usd and prix_achat_cdf and taux:
        prix_achat_usd = float(prix_achat_cdf) / taux

    prix_vente_cdf = mouvement.pvcdf
    if not prix_vente_cdf and prix_achat_cdf:
        prix_vente_cdf = float(prix_achat_cdf) * indice
    if not prix_vente_cdf and article is not None:
        prix_vente_cdf = article.prix_vente_cdf
    prix_vente_usd = mouvement.pvusd or mouvement.prix_vente
    if not prix_vente_usd and prix_vente_cdf and taux:
        prix_vente_usd = float(prix_vente_cdf) / taux
    if not prix_vente_usd and article is not None:
        prix_vente_usd = article.prix_vente

    lot = Lot.objects.create(
        article=mouvement.article,
        emballage=mouvement.emballage,
        numero_lot=mouvement.numero_lot,
        quantite_initiale=float(mouvement.qte_entree),
        quantite_disponible=float(mouvement.qte_entree),
        date_enregistrement=(mouvement.created_at.date()
                             if mouvement.created_at else timezone.localdate()),
        date_operation=_date_operation(mouvement),
        date_expiration=mouvement.date_expiration,
        mouvement_entree=mouvement,
        sirccussal=mouvement.sirccussal,
        user=mouvement.user or mouvement.codeuser,
        prix_achat_cdf=prix_achat_cdf,
        prix_achat_usd=prix_achat_usd,
        prix_vente_cdf=prix_vente_cdf,
        prix_vente_usd=prix_vente_usd,
        taux_change=taux,
        indice_vente=indice,
        valeur_totale=(float(mouvement.qte_entree) * float(prix_achat_cdf)
                       if prix_achat_cdf else None),
    )
    mouvement.lot = lot
    mouvement.save(update_fields=['lot', 'updated_at'])
    return lot


def _lots_fefo(article_id, emballage_id, agence_id, aujourdhui,
               lot_id=None, exclure_perimes=True):
    """Lots verrouillés, triés FEFO : péremption la plus proche d'abord.

    Les lots SANS date de péremption passent APRÈS ceux qui en ont une : on ne
    leur attribue jamais de date fictive. Les lots périmés ou bloqués sont
    exclus des sorties automatiques.
    """
    qs = (Lot.objects.select_for_update()
          .filter(article_id=article_id, emballage_id=emballage_id,
                  quantite_disponible__gt=0, bloque=False))
    if agence_id:
        qs = qs.filter(Q(sirccussal_id=agence_id) | Q(sirccussal__isnull=True))
    if lot_id:
        qs = qs.filter(id=lot_id)
    if exclure_perimes:
        qs = qs.exclude(date_expiration__lt=aujourdhui)
    return list(qs.order_by(F('date_expiration').asc(nulls_last=True),
                            'created_at', 'id'))


def _stock_global(article_id, emballage_id, agence_id=None):
    """Stock GLOBAL calculé par les mouvements de la PHARMACIE.

    Même définition que `getstockproduit` et les statistiques : entrées moins
    sorties, pour le produit, le conditionnement et l'agence. C'est le second
    côté de l'égalité contrôlée par `ecarts_lots`.
    """
    qs = Fmvts.objects.filter(location_id='PHARMACIE', article_id=article_id,
                              emballage_id=emballage_id)
    if agence_id:
        qs = qs.filter(Q(sirccussal_id=agence_id) | Q(sirccussal__isnull=True))
    entrees = (qs.filter(ajustement_id__in=TYPES_ENTREE)
               .aggregate(t=Sum('qte_entree'))['t'] or 0)
    sorties = (qs.filter(ajustement_id__in=TYPES_SORTIE)
               .aggregate(t=Sum('qte_sortie'))['t'] or 0)
    return float(entrees) - float(sorties)


def sortir_stock_fefo(article_id, emballage_id, quantite, agence_id,
                      ajustement_id, user, extra=None, lot_id=None,
                      exclure_perimes=True):
    """Sort `quantite` d'un produit en consommant les lots en FEFO.

    Retourne la liste des `Fmvts` créés (un par lot utilisé). Lève
    `StockInsuffisant` sans rien écrire si la quantité totale ne peut pas être
    couverte — aucune sortie partielle n'est laissée derrière elle.
    """
    quantite = float(quantite or 0)
    if quantite <= 0:
        raise StockInsuffisant("La quantité doit être strictement positive.")
    aujourdhui = timezone.localdate()
    extra = dict(extra or {})
    prix_total_unitaire = extra.pop('prix_total_unitaire', None)
    for interdit in ('article', 'article_id', 'emballage', 'emballage_id',
                     'qte_sortie', 'lot', 'lot_id', 'ajustement',
                     'ajustement_id'):
        extra.pop(interdit, None)

    with transaction.atomic():
        # GARDE-FOU : JAMAIS DE STOCK GLOBAL NÉGATIF. Les lots peuvent être
        # en avance sur le stock global (sortie historique passée hors FEFO) :
        # vendre la différence ferait passer le stock sous zéro. La quantité
        # réellement sortable est donc le MINIMUM des deux mécanismes.
        disponible_global = _stock_global(article_id, emballage_id, agence_id)
        if disponible_global + 0.000001 < quantite:
            raise StockInsuffisant(
                "Stock insuffisant : %s unité(s) disponible(s) pour %s "
                "demandée(s)." % (max(disponible_global, 0), quantite))
        lots = _lots_fefo(article_id, emballage_id, agence_id, aujourdhui,
                          lot_id=lot_id, exclure_perimes=exclure_perimes)

        # REPLI POUR UNE DONNÉE HISTORIQUE SANS LOT (avant la reprise). Le
        # mécanisme normal est FEFO ; ce repli évite seulement de bloquer une
        # sortie sur une entrée ancienne qui n'a pas encore de lot. Il ne
        # s'applique JAMAIS à un lot explicitement demandé.
        if not lots and not lot_id:
            if disponible_global < quantite:
                raise StockInsuffisant(
                    "Stock insuffisant : %s unité(s) disponible(s) pour %s "
                    "demandée(s)." % (disponible_global, quantite))
            champs = dict(extra)
            champs.update({
                'location_id': champs.get('location_id', 'PHARMACIE'),
                'datemvt': champs.get('datemvt') or aujourdhui.isoformat(),
                'ndatemvt': champs.get('ndatemvt')
                            or int(aujourdhui.strftime('%Y%m%d')),
                'article_id': article_id,
                'emballage_id': emballage_id,
                'lot': None,
                'qte_sortie': quantite,
                'ajustement_id': ajustement_id,
                'user': user,
                'codeuser': user,
                'sirccussal_id': agence_id,
            })
            if prix_total_unitaire is not None:
                champs['prix_total'] = round(
                    float(prix_total_unitaire) * quantite, 2)
            return [Fmvts.objects.create(**champs)]

        allocations = []
        restant = quantite
        for lot in lots:
            if restant <= 0:
                break
            pris = min(float(lot.quantite_disponible), restant)
            if pris <= 0:
                continue
            allocations.append((lot, pris))
            restant -= pris
        if restant > 0:
            if lot_id:
                raise StockInsuffisant(
                    "Le lot sélectionné n'a pas assez de quantité disponible.")
            raise StockInsuffisant(
                "Stock insuffisant : %s unité(s) disponible(s) pour %s "
                "demandée(s)." % (quantite - restant, quantite))

        mouvements = []
        for lot, pris in allocations:
            champs = dict(extra)
            champs.update({
                'location_id': champs.get('location_id', 'PHARMACIE'),
                'datemvt': champs.get('datemvt') or aujourdhui.isoformat(),
                'ndatemvt': champs.get('ndatemvt')
                            or int(aujourdhui.strftime('%Y%m%d')),
                'article_id': article_id,
                'emballage_id': emballage_id,
                'lot': lot,
                'qte_sortie': pris,
                'ajustement_id': ajustement_id,
                'user': user,
                'codeuser': user,
                'sirccussal_id': lot.sirccussal_id or agence_id,
            })
            if prix_total_unitaire is not None:
                champs['prix_total'] = round(
                    float(prix_total_unitaire) * pris, 2)
            mouvements.append(Fmvts.objects.create(**champs))
            lot.quantite_disponible = float(lot.quantite_disponible) - pris
            lot.save(update_fields=['quantite_disponible', 'updated_at'])
        return mouvements


def ecarts_lots(agence_id=None):
    """CONTRÔLE DE COHÉRENCE : stock global vs somme des lots.

    Rend une liste de dictionnaires `{article, emballage, global, lots, ecart}`
    pour chaque produit dont la somme des quantités disponibles des lots
    diffère du stock calculé par les mouvements de la PHARMACIE. Une liste vide
    signifie que les deux mécanismes racontent la même histoire.

    Ce contrôle ne corrige rien : il SIGNALE. Une divergence vient d'un circuit
    qui a écrit un mouvement sans passer par `sortir_stock_fefo` (écran ancien)
    ou d'une donnée historique reprise avant l'existence des lots.
    """
    mouvements = Fmvts.objects.filter(location_id='PHARMACIE')
    if agence_id:
        mouvements = mouvements.filter(Q(sirccussal_id=agence_id)
                                       | Q(sirccussal__isnull=True))
    totaux_entrees = {}
    for ligne in (mouvements.filter(ajustement_id__in=TYPES_ENTREE)
                  .values('article_id', 'emballage_id')
                  .annotate(total=Sum('qte_entree'))):
        totaux_entrees[(ligne['article_id'], ligne['emballage_id'])] = float(
            ligne['total'] or 0)
    totaux_sorties = {}
    for ligne in (mouvements.filter(ajustement_id__in=TYPES_SORTIE)
                  .values('article_id', 'emballage_id')
                  .annotate(total=Sum('qte_sortie'))):
        totaux_sorties[(ligne['article_id'], ligne['emballage_id'])] = float(
            ligne['total'] or 0)

    lots_qs = Lot.objects.all()
    if agence_id:
        lots_qs = lots_qs.filter(Q(sirccussal_id=agence_id)
                                 | Q(sirccussal__isnull=True))
    totaux_lots = {}
    for ligne in (lots_qs.values('article_id', 'emballage_id')
                  .annotate(total=Sum('quantite_disponible'))):
        totaux_lots[(ligne['article_id'], ligne['emballage_id'])] = float(
            ligne['total'] or 0)

    cles = set(totaux_entrees) | set(totaux_sorties) | set(totaux_lots)
    ecarts = []
    for cle in cles:
        global_ = (totaux_entrees.get(cle, 0.0)
                   - totaux_sorties.get(cle, 0.0))
        lots = totaux_lots.get(cle, 0.0)
        if abs(global_ - lots) > 0.0001:
            ecarts.append({
                'article': cle[0],
                'emballage': cle[1],
                'global': round(global_, 2),
                'lots': round(lots, 2),
                'ecart': round(lots - global_, 2),
            })
    ecarts.sort(key=lambda e: (str(e['article']), str(e['emballage'])))
    return ecarts
