# -*- coding: utf-8 -*-
"""RAPPORTS DES TRANSFERTS ET RÉQUISITIONS PHARMACEUTIQUES (tâche 158).

Le rapport ne lit QUE les opérations réelles déjà enregistrées :

  * `TransfertProduitService` — réquisition, transfert, service, demandeur,
    opérateur, quantités, statut ;
  * `ConsommationAccessoire` — consommations, statuts, validations, sorties ;
  * `Farticle` — prix et devise (le prix HISTORIQUE figé au transfert est
    prioritaire ; le prix courant n'est qu'un repli signalé) ;
  * `_stock_pharmacie_agence` — stock principal, jamais recalculé à partir
    des transferts.

Aucun modèle de stock ou de transfert n'est dupliqué. Aucune écriture.
"""
from datetime import datetime
from io import BytesIO

from django.db.models import Prefetch, Q
from django.db.models import Q, Sum
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)
from xml.sax.saxutils import escape

from gestionstock.models import Farticle, Fmvts
from parametrage.models import CustomUser, succursales_accessibles

from .models import ConsommationAccessoire, TransfertProduitService
from .rapport_theme import (dessiner_entete_et_pied, marge_haute,
                            styles_de_base)
from .report_logo import logo_de

TITRE = 'RAPPORT DES TRANSFERTS ET RÉQUISITIONS PHARMACEUTIQUES'


def _entier(valeur):
    try:
        return int(valeur)
    except (TypeError, ValueError):
        return 0


def _date(valeur):
    brut = (valeur or '').strip()
    if not brut:
        return None
    try:
        return datetime.strptime(brut, '%Y-%m-%d').date()
    except ValueError:
        return None


def _nom(user):
    if user is None:
        return '—'
    return (user.get_full_name() or user.username or '—')


def _dt(valeur):
    if not valeur:
        return '—'
    try:
        valeur = timezone.localtime(valeur)
    except Exception:
        pass
    return valeur.strftime('%d/%m/%Y %H:%M')


def _produit(transfert):
    nom = (transfert.article.designation
           if transfert.article else '—')
    if transfert.emballage and transfert.emballage.designation:
        return '%s (%s)' % (nom, transfert.emballage.designation)
    return nom


def _prix(transfert):
    """(prix unitaire, devise, prix historique réellement présent)."""
    if transfert.prix_unitaire is not None:
        return (float(transfert.prix_unitaire),
                (transfert.devise or 'USD').upper(), True)
    article = transfert.article
    if article is None:
        return 0.0, 'USD', False
    from .views import _prix_et_devise_article
    prix, devise = _prix_et_devise_article(article, transfert.emballage)
    return prix, devise, False


def _stock_pharmacie_a_date(agence_id, article_id, emballage_id, date):
    """Stock calculé à partir des mouvements connus JUSQU'À cette date."""
    if date is None:
        return None
    qs = Fmvts.objects.filter(location_id='PHARMACIE', article_id=article_id,
                              emballage_id=emballage_id)
    if agence_id:
        qs = qs.filter(Q(sirccussal_id=agence_id) | Q(sirccussal__isnull=True))
    qs = qs.filter(ndatemvt__lte=int(date.strftime('%Y%m%d')))
    entrees = (qs.filter(ajustement_id__in=('ACH', 'PAT', 'TRFR', 'INV', 'ENTD'))
               .aggregate(total=Sum('qte_entree'))['total'] or 0)
    sorties = (qs.filter(ajustement_id__in=('VTE', 'TRTO', 'FACT', 'DECL',
                                            'INV', 'CONS'))
               .aggregate(total=Sum('qte_sortie'))['total'] or 0)
    return int(float(entrees) - float(sorties))


def _scope(request):
    qs = (TransfertProduitService.objects
          .select_related('article', 'emballage', 'service', 'demande_par',
                          'transfere_par', 'sirccussal')
          .prefetch_related(Prefetch(
              'consommations',
              queryset=(ConsommationAccessoire.objects
                        .select_related('user', 'validee_par', 'mouvement',
                                        'patient', 'consultation',
                                        'passage', 'passage__consultation',
                                        'transfert__service', 'sirccussal')
                        .order_by('date', 'id')))))
    if request.user.surcu_id:
        qs = qs.filter(
            Q(sirccussal__in=succursales_accessibles(request.user))
            | Q(sirccussal__isnull=True))
    return qs


def lire_filtres(request):
    return {
        'debut': _date(request.GET.get('date_debut')),
        'fin': _date(request.GET.get('date_fin')),
        'demandeur_id': _entier(request.GET.get('demandeur')),
        'operateur_id': _entier(request.GET.get('operateur')),
        'produit_id': (request.GET.get('produit') or '').strip(),
    }


def construire_rapport(request):
    """Construit le résumé, les totaux et l'historique détaillé."""
    filtres = lire_filtres(request)
    base = _scope(request)

    # OPTIONS DES FILTRES : sur tout le périmètre, pas sur la période — une
    # option ne doit pas disparaître parce qu'on a déjà filtré.
    demandeur_ids = (base.exclude(demande_par__isnull=True)
                     .values_list('demande_par_id', flat=True).distinct())
    operateur_ids = set(
        base.exclude(transfere_par__isnull=True)
        .values_list('transfere_par_id', flat=True).distinct())
    operateur_ids |= set(
        ConsommationAccessoire.objects
        .filter(transfert__in=base, validee_par__isnull=False)
        .values_list('validee_par_id', flat=True).distinct())
    produit_ids = (base.exclude(article__isnull=True)
                   .values_list('article_id', flat=True).distinct())

    demandeurs = CustomUser.objects.filter(id__in=demandeur_ids).order_by(
        'first_name', 'last_name', 'username')
    operateurs = CustomUser.objects.filter(id__in=operateur_ids).order_by(
        'first_name', 'last_name', 'username')
    produits = Farticle.objects.filter(article__in=produit_ids).order_by(
        'designation')

    qs = base
    if filtres['debut']:
        qs = qs.filter(date_demande__date__gte=filtres['debut'])
    if filtres['fin']:
        qs = qs.filter(date_demande__date__lte=filtres['fin'])
    if filtres['demandeur_id']:
        qs = qs.filter(demande_par_id=filtres['demandeur_id'])
    if filtres['produit_id']:
        qs = qs.filter(article_id=filtres['produit_id'])
    if filtres['operateur_id']:
        qs = qs.filter(
            Q(transfere_par_id=filtres['operateur_id'])
            | Q(consommations__validee_par_id=filtres['operateur_id'])
        ).distinct()
    transferts = list(qs.order_by('date_demande', 'id'))

    from .views import _stock_pharmacie_agence
    agence_id = request.user.surcu_id if request.user.surcu_id else None

    resume = {}
    stock_cache = {}
    stock_demande_cache = {}
    prix_manquants = 0
    for transfert in transferts:
        if transfert.statut not in ('DEMANDE', 'TRANSFERE'):
            continue
        prix, devise, historique = _prix(transfert)
        cle = (transfert.article_id, transfert.emballage_id, devise)
        ligne = resume.setdefault(cle, {
            'article_id': transfert.article_id,
            'emballage_id': transfert.emballage_id,
            'produit': _produit(transfert),
            'devise': devise,
            'stock': 0.0,
            'stock_demande': None,
            'demande': 0.0,
            'transfere': 0.0,
            'consomme': 0.0,
            'restant': 0.0,
            'prix_unitaire': prix,
            'valeur_transferee': 0.0,
            'valeur_consommee': 0.0,
            'valeur_attente': 0.0,
            'valeur_validee': 0.0,
            'prix_historique': True,
        })
        if cle not in stock_cache:
            stock_cache[cle] = _stock_pharmacie_agence(
                agence_id, transfert.article_id, transfert.emballage_id)
        ligne['stock'] = stock_cache[cle]
        date_demande = (transfert.date_demande.date()
                        if transfert.date_demande else None)
        cle_hist = (cle, date_demande)
        if cle_hist not in stock_demande_cache:
            stock_demande_cache[cle_hist] = _stock_pharmacie_a_date(
                agence_id, transfert.article_id, transfert.emballage_id,
                date_demande)
        if ligne['stock_demande'] is None:
            ligne['stock_demande'] = stock_demande_cache[cle_hist]
        ligne['demande'] += float(transfert.quantite_demandee or 0)

        if transfert.statut == 'TRANSFERE':
            transfere = float(transfert.quantite_transferee or 0)
            consomme = transfert.quantite_consommee
            ligne['transfere'] += transfere
            ligne['consomme'] += consomme
            ligne['restant'] += transfert.quantite_restante
            ligne['valeur_transferee'] += transfere * prix
            ligne['valeur_consommee'] += consomme * prix
            ligne['valeur_attente'] += (
                transfert.quantite_consommee_en_attente * prix)
            ligne['valeur_validee'] += (
                transfert.quantite_consommee_validee * prix)
            if not historique:
                prix_manquants += 1
                ligne['prix_historique'] = False

    resume = sorted(resume.values(),
                    key=lambda l: (l['produit'], l['devise']))
    totaux = {
        'demande': 0.0, 'transfere': 0.0,
        'consomme': 0.0, 'restant': 0.0,
        'valeurs': {},
    }
    for ligne in resume:
        if ligne['transfere']:
            ligne['prix_unitaire'] = (
                ligne['valeur_transferee'] / ligne['transfere'])
        totaux['demande'] += ligne['demande']
        totaux['transfere'] += ligne['transfere']
        totaux['consomme'] += ligne['consomme']
        totaux['restant'] += ligne['restant']
        valeurs = totaux['valeurs'].setdefault(ligne['devise'], {
            'transfere': 0.0, 'consomme': 0.0,
            'attente': 0.0, 'validee': 0.0,
        })
        valeurs['transfere'] += ligne['valeur_transferee']
        valeurs['consomme'] += ligne['valeur_consommee']
        valeurs['attente'] += ligne['valeur_attente']
        valeurs['validee'] += ligne['valeur_validee']
    totaux['valeurs'] = [
        {'devise': devise, **valeurs}
        for devise, valeurs in sorted(totaux['valeurs'].items())
    ]

    detail = []
    for transfert in transferts:
        prix, devise, historique = _prix(transfert)
        commun = {
            'produit': _produit(transfert),
            'service': (transfert.service.designation
                        if transfert.service else '—'),
            'demandeur': _nom(transfert.demande_par),
            'date_demande': _dt(transfert.date_demande),
            'quantite_demandee': float(transfert.quantite_demandee or 0),
            'operateur_transfert': _nom(transfert.transfere_par),
            'date_transfert': _dt(transfert.date_transfert),
            'quantite_transferee': float(transfert.quantite_transferee or 0),
            'quantite_restante': transfert.quantite_restante,
            'statut_transfert': transfert.get_statut_display(),
            'prix_unitaire': prix,
            'devise': devise,
            'prix_historique': historique,
            'stock_demande': _stock_pharmacie_a_date(
                agence_id, transfert.article_id, transfert.emballage_id,
                transfert.date_demande.date() if transfert.date_demande else None),
            'stock_actuel': _stock_pharmacie_agence(
                agence_id, transfert.article_id, transfert.emballage_id),
            'transfert_id': transfert.id,
            'consommation_id': None,
        }
        consommations = list(transfert.consommations.all())
        if consommations:
            for conso in consommations:
                detail.append(dict(
                    commun,
                    consommation_id=conso.id,
                    quantite_consommation=float(conso.quantite or 0),
                    date_consommation=_dt(conso.date),
                    utilisateur_consommation=_nom(conso.user),
                    destination=conso.patient_ou_consultation_local,
                    statut_consommation=conso.get_statut_display(),
                    date_validation=_dt(conso.date_validation),
                    valideur=_nom(conso.validee_par),
                    quantite_sortie=(float(conso.quantite_sortie)
                                     if conso.quantite_sortie is not None
                                     else None),
                ))
        else:
            detail.append(dict(
                commun,
                quantite_consommation=0.0,
                date_consommation='—',
                utilisateur_consommation='—',
                destination='—',
                statut_consommation='—',
                date_validation='—',
                valideur='—',
                quantite_sortie=None,
            ))

    # DÉDOUBLONNAGE : une même opération ne doit pas être répétée par une
    # jointure. Les opérations réellement distinctes sont conservées.
    vus_detail = set()
    detail_unique = []
    for ligne in detail:
        cle_detail = (ligne.get('transfert_id'), ligne.get('consommation_id'))
        if cle_detail in vus_detail:
            continue
        vus_detail.add(cle_detail)
        detail_unique.append(ligne)
    detail = detail_unique

    # Libellés des filtres, pour l'écran ET le PDF.
    demandeur = (CustomUser.objects.filter(
        id=filtres['demandeur_id']).first()
        if filtres['demandeur_id'] else None)
    operateur = (CustomUser.objects.filter(
        id=filtres['operateur_id']).first()
        if filtres['operateur_id'] else None)
    produit_filtre = (Farticle.objects.filter(
        article=filtres['produit_id']).first()
        if filtres['produit_id'] else None)
    if filtres['debut'] and filtres['fin']:
        periode = 'du %s au %s' % (
            filtres['debut'].strftime('%d/%m/%Y'),
            filtres['fin'].strftime('%d/%m/%Y'))
    elif filtres['debut']:
        periode = 'à partir du %s' % filtres['debut'].strftime('%d/%m/%Y')
    elif filtres['fin']:
        periode = "jusqu'au %s" % filtres['fin'].strftime('%d/%m/%Y')
    else:
        periode = 'toutes les dates'

    succursale = getattr(request.user, 'surcu', None)
    societe = getattr(succursale, 'societe', None) if succursale else None
    return {
        'titre': TITRE,
        'filtres': filtres,
        'demandeurs': demandeurs,
        'operateurs': operateurs,
        'produits': produits,
        'resume': resume,
        'totaux': totaux,
        'detail': detail,
        'prix_manquants': prix_manquants,
        'labels': {
            'periode': periode,
            'demandeur': _nom(demandeur) if demandeur else 'Tous',
            'operateur': _nom(operateur) if operateur else 'Tous',
            'produit': (produit_filtre.designation
                        if produit_filtre else 'Tous'),
            'societe': societe.libelle if societe else '—',
            'succursale': (succursale.designation
                           if succursale else 'Toutes les succursales'),
            'genere_le': timezone.localtime().strftime('%d/%m/%Y %H:%M'),
            'utilisateur': _nom(request.user),
        },
    }


def _montant(valeur, devise):
    return '%s %s' % (f'{float(valeur or 0):,.2f}'.replace(',', ' '), devise)


def _p(value, style):
    return Paragraph(escape(str(value if value is not None else '—')), style)


def generer_rapport_pdf(rapport, request):
    """PDF professionnel, mêmes données que l'aperçu."""
    base = styles_de_base()
    titre = ParagraphStyle('RapportTitre', parent=base['TitreDocument'],
                           fontSize=14, leading=17, alignment=TA_CENTER)
    meta = ParagraphStyle('RapportMeta', parent=base['Normal'],
                          fontName='Helvetica', fontSize=8, leading=11)
    meta_gras = ParagraphStyle('RapportMetaGras', parent=meta,
                               fontName='Helvetica-Bold')
    section = ParagraphStyle('RapportSection', parent=base['SousTitre'],
                             fontSize=10, leading=13)
    petit = ParagraphStyle('RapportPetit', parent=base['Normal'],
                           fontName='Helvetica', fontSize=6.5, leading=8)
    petit_b = ParagraphStyle('RapportPetitB', parent=petit,
                             fontName='Helvetica-Bold')
    total = ParagraphStyle('RapportTotal', parent=petit,
                           fontName='Helvetica-Bold', alignment=TA_RIGHT)

    pagesize = landscape(A4)
    largeur = pagesize[0] - 2.4 * cm
    story = [
        Paragraph(TITRE, titre),
        Spacer(1, 6),
    ]
    labels = rapport['labels']
    story += [
        Paragraph('Établissement : <b>%s</b> — Succursale : <b>%s</b>' % (
            escape(labels['societe']), escape(labels['succursale'])), meta),
        Paragraph('Période : <b>%s</b> — Demandeur : <b>%s</b> — '
                  'Opérateur : <b>%s</b> — Produit : <b>%s</b>' % (
                      escape(labels['periode']), escape(labels['demandeur']),
                      escape(labels['operateur']), escape(labels['produit'])),
                  meta),
        Paragraph('Généré le %s par <b>%s</b>' % (
            escape(labels['genere_le']), escape(labels['utilisateur'])), meta),
        Spacer(1, 8),
        Paragraph('TABLEAU RÉCAPITULATIF PAR PRODUIT', section),
    ]

    entetes = ['Produit', 'Stock', 'Demandé', 'Transféré', 'Consommé',
               'Restant', 'Prix unit.', 'Valeur transférée']
    donnees = [[_p(h, petit_b) for h in entetes]]
    for ligne in rapport['resume']:
        donnees.append([
            _p(ligne['produit'], petit),
            _p('%g' % ligne['stock'], petit),
            _p('%g' % ligne['demande'], petit),
            _p('%g' % ligne['transfere'], petit),
            _p('%g' % ligne['consomme'], petit),
            _p('%g' % ligne['restant'], petit),
            _p(_montant(ligne['prix_unitaire'], ligne['devise']), petit),
            _p(_montant(ligne['valeur_transferee'], ligne['devise']), petit),
        ])
    valeurs_totales = '\n'.join(
        _montant(v['transfere'], v['devise'])
        for v in rapport['totaux']['valeurs']) or '—'
    donnees.append([
        _p('TOTAL', petit_b),
        _p('', petit),
        _p('%g' % rapport['totaux']['demande'], total),
        _p('%g' % rapport['totaux']['transfere'], total),
        _p('%g' % rapport['totaux']['consomme'], total),
        _p('%g' % rapport['totaux']['restant'], total),
        _p('—', petit),
        Paragraph(escape(valeurs_totales).replace('\n', '<br/>'), total),
    ])
    ratios = [0.22, 0.07, 0.09, 0.09, 0.09, 0.09, 0.13, 0.22]
    table = Table(donnees, colWidths=[largeur * r for r in ratios],
                  repeatRows=1)
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#DDE3EA')),
        ('GRID', (0, 0), (-1, -1), 0.35, colors.HexColor('#9AA5B1')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('ALIGN', (1, 1), (-1, -1), 'RIGHT'),
        ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#EEF1F5')),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ('LEFTPADDING', (0, 0), (-1, -1), 3),
        ('RIGHTPADDING', (0, 0), (-1, -1), 3),
    ]))
    story += [table, Spacer(1, 8)]

    story.append(Paragraph('VALORISATION PAR DEVISE', section))
    val_entetes = ['Devise', 'Valeur transférée', 'Valeur consommée',
                   'En attente de validation', 'Validée (sortie définitive)']
    val_donnees = [[_p(h, petit_b) for h in val_entetes]]
    for v in rapport['totaux']['valeurs']:
        val_donnees.append([
            _p(v['devise'], petit),
            _p(_montant(v['transfere'], v['devise']), petit),
            _p(_montant(v['consomme'], v['devise']), petit),
            _p(_montant(v['attente'], v['devise']), petit),
            _p(_montant(v['validee'], v['devise']), petit),
        ])
    if len(val_donnees) == 1:
        val_donnees.append([_p('Aucune valorisation disponible.', petit)] +
                           [_p('', petit)] * 4)
    val_table = Table(val_donnees, colWidths=[largeur * r for r in
                                              [0.12, 0.22, 0.22, 0.22, 0.22]],
                      repeatRows=1)
    val_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#DDE3EA')),
        ('GRID', (0, 0), (-1, -1), 0.35, colors.HexColor('#9AA5B1')),
        ('ALIGN', (1, 1), (-1, -1), 'RIGHT'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
    ]))
    story += [val_table, Spacer(1, 4)]
    if rapport['prix_manquants']:
        story.append(Paragraph(
            "%s transfert(s) sans prix historique enregistré : valorisé(s) au "
            "prix actuel du produit." % rapport['prix_manquants'], meta))
    story += [Spacer(1, 8),
              Paragraph('HISTORIQUE DÉTAILLÉ DES OPÉRATIONS', section)]

    det_entetes = ['Produit', 'Service', 'Demandeur', 'Date réq.', 'Qté dem.',
                   'Transféré par', 'Date transfert', 'Qté transf.',
                   'Qté consommée', 'Restant', 'Date conso', 'Agent conso',
                   'Statut conso', 'Date validation', 'Validé par',
                   'Qté sortie', 'Statut transfert']
    det = [[_p(h, petit_b) for h in det_entetes]]
    for ligne in rapport['detail']:
        det.append([
            _p(ligne['produit'], petit),
            _p(ligne['service'], petit),
            _p(ligne['demandeur'], petit),
            _p(ligne['date_demande'], petit),
            _p('%g' % ligne['quantite_demandee'], petit),
            _p(ligne['operateur_transfert'], petit),
            _p(ligne['date_transfert'], petit),
            _p('%g' % ligne['quantite_transferee'], petit),
            _p('%g' % ligne['quantite_consommation'], petit),
            _p('%g' % ligne['quantite_restante'], petit),
            _p(ligne['date_consommation'], petit),
            _p(ligne['utilisateur_consommation'], petit),
            _p(ligne['statut_consommation'], petit),
            _p(ligne['date_validation'], petit),
            _p(ligne['valideur'], petit),
            _p('—' if ligne['quantite_sortie'] is None
               else '%g' % ligne['quantite_sortie'], petit),
            _p(ligne['statut_transfert'], petit),
        ])
    if len(det) == 1:
        det.append([_p('Aucune opération pour ces filtres.', petit)] +
                   [_p('', petit)] * (len(det_entetes) - 1))
    det_ratios = [0.11, 0.065, 0.065, 0.06, 0.04, 0.065, 0.06, 0.04,
                  0.035, 0.04, 0.06, 0.065, 0.065, 0.06, 0.065, 0.04,
                  0.065]
    det_table = Table(det, colWidths=[largeur * r for r in det_ratios],
                      repeatRows=1)
    det_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#DDE3EA')),
        ('GRID', (0, 0), (-1, -1), 0.3, colors.HexColor('#9AA5B1')),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('TOPPADDING', (0, 0), (-1, -1), 1.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 1.5),
        ('LEFTPADDING', (0, 0), (-1, -1), 2),
        ('RIGHTPADDING', (0, 0), (-1, -1), 2),
    ]))
    story.append(det_table)

    succursale = getattr(request.user, 'surcu', None)
    logo = logo_de(succursale)
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=pagesize,
        leftMargin=1.2 * cm, rightMargin=1.2 * cm,
        topMargin=marge_haute(), bottomMargin=3.4 * cm,
        pageCompression=0,
        title=TITRE,
        author=labels['utilisateur'],
    )

    def entete_pied(canvas, document):
        dessiner_entete_et_pied(
            canvas, document, succursale, logo=logo,
            mention='Rapport transferts et réquisitions')

    doc.build(story, onFirstPage=entete_pied, onLaterPages=entete_pied)
    pdf = buffer.getvalue()
    buffer.close()
    return pdf
