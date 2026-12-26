# -*- coding: utf-8 -*-
"""RAPPORT DES CONSOMMATIONS DE PRODUITS — PHARMACIE.

Réutilise les consommations existantes (`ConsommationAccessoire`) et le système
commun des rapports (`rapport_theme` / `report_logo`) : en-tête, logo, pied de
page et cachet identiques aux autres documents. Aucune écriture.
"""
from datetime import datetime
from io import BytesIO
from xml.sax.saxutils import escape

from django.db.models import Q
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from gestionstock.models import Farticle, Flocation
from parametrage.models import succursales_accessibles

from .models import (CategorieMalade, ConsommationAccessoire,
                     STATUTS_CONSOMMATION)
from .rapport_theme import (dessiner_entete_et_pied, marge_haute,
                            styles_de_base)
from .report_logo import logo_de

TITRE = 'RAPPORT DES CONSOMMATIONS DE PRODUITS'


def _p(texte, style):
    return Paragraph(escape('' if texte is None else str(texte)), style)


def _entier(valeur):
    try:
        return int(valeur)
    except (TypeError, ValueError):
        return 0


def _date(valeur):
    brut = (valeur or '').strip()
    try:
        return datetime.strptime(brut, '%Y-%m-%d').date()
    except (TypeError, ValueError):
        return None


def _nom(user):
    if user is None:
        return '—'
    return user.get_full_name() or user.username or '—'


def _date_heure(valeur):
    if not valeur:
        return '—'
    return valeur.strftime('%d/%m/%Y %H:%M')


def _scope(request):
    qs = (ConsommationAccessoire.objects
          .exclude(statut='ANNULEE')
          .select_related('patient', 'patient__categorie_malade',
                          'consultation', 'consultation__medecin',
                          'passage', 'passage__consultation', 'transfert',
                          'transfert__service',
                          'medecin_prescripteur', 'user', 'article',
                          'emballage', 'transfert', 'sirccussal'))
    if getattr(request.user, 'is_superuser', False):
        return qs
    if not getattr(request.user, 'surcu_id', None):
        return qs.none()
    return qs.filter(
        Q(sirccussal__in=succursales_accessibles(request.user))
        | Q(sirccussal__isnull=True))


def lire_filtres(request):
    categorie = (request.GET.get('categorie') or '').strip()
    return {
        'debut': _date(request.GET.get('date_debut')),
        'fin': _date(request.GET.get('date_fin')),
        'medecin_id': _entier(request.GET.get('medecin')),
        'agent_id': _entier(request.GET.get('agent')),
        'patient_id': _entier(request.GET.get('patient')),
        'site_id': _entier(request.GET.get('site')),
        'consultation_id': _entier(request.GET.get('consultation')),
        'categorie': categorie,
        'produit_id': (request.GET.get('produit') or '').strip(),
    }


def _taux(request):
    taux = None
    if getattr(request.user, 'surcu', None):
        societe = getattr(request.user.surcu, 'societe', None)
        taux = getattr(societe, 'taux_change', None) if societe else None
    if not taux:
        taux = Flocation.objects.filter(
            location='PHARMACIE').values_list('txchange', flat=True).first()
    try:
        taux = float(taux) if taux else None
    except (TypeError, ValueError):
        taux = None
    return taux if taux and taux > 0 else None


def _prix_ligne(conso, taux):
    """(prix unitaire USD, prix unitaire CDF) de la consommation."""
    transaction = conso.transfert
    if transaction is not None and transaction.prix_unitaire is not None:
        prix = float(transaction.prix_unitaire or 0)
        devise = (transaction.devise or 'USD').upper()
        if devise == 'CDF':
            return (prix / taux if taux else 0.0), prix
        return prix, (prix * taux if taux else 0.0)
    article = conso.article
    usd = float(article.prix_achat or 0) if article else 0.0
    cdf = float(article.prix_achat_cdf or 0) if article else 0.0
    if not usd and cdf and taux:
        usd = cdf / taux
    if not cdf and usd and taux:
        cdf = usd * taux
    return usd, cdf


def construire_rapport(request):
    filtres = lire_filtres(request)
    base = _scope(request)
    taux = _taux(request)
    libelles_statut = dict(STATUTS_CONSOMMATION)

    medecins = (base.exclude(medecin_prescripteur__isnull=True)
                .values('medecin_prescripteur_id',
                        'medecin_prescripteur__Nom').distinct()
                .order_by('medecin_prescripteur__Nom'))
    agents = (base.exclude(user__isnull=True)
              .values('user_id', 'user__first_name', 'user__last_name',
                      'user__username').distinct()
              .order_by('user__first_name', 'user__last_name', 'user__username'))
    patients = (base.exclude(patient__isnull=True)
                .values('patient_id', 'patient__nom').distinct()
                .order_by('patient__nom'))
    categories = (CategorieMalade.objects
                  .filter(id__in=base.exclude(patient__categorie_malade__isnull=True)
                          .values_list('patient__categorie_malade_id', flat=True))
                  .order_by('designation'))
    produits = (Farticle.objects
                .filter(article__in=base.exclude(article__isnull=True)
                        .values_list('article_id', flat=True))
                .order_by('designation'))
    sites = (base.exclude(sirccussal__isnull=True)
             .values('sirccussal_id', 'sirccussal__designation')
             .distinct().order_by('sirccussal__designation'))
    consultations = (base.exclude(consultation__isnull=True)
                     .values('consultation_id', 'consultation__numeFiche')
                     .distinct().order_by('-consultation_id'))

    qs = base
    if filtres['debut']:
        qs = qs.filter(date__date__gte=filtres['debut'])
    if filtres['fin']:
        qs = qs.filter(date__date__lte=filtres['fin'])
    if filtres['medecin_id']:
        qs = qs.filter(medecin_prescripteur_id=filtres['medecin_id'])
    if filtres['agent_id']:
        qs = qs.filter(user_id=filtres['agent_id'])
    if filtres['patient_id']:
        qs = qs.filter(patient_id=filtres['patient_id'])
    if filtres['site_id']:
        qs = qs.filter(sirccussal_id=filtres['site_id'])
    if filtres['consultation_id']:
        qs = qs.filter(consultation_id=filtres['consultation_id'])
    if filtres['categorie']:
        if filtres['categorie'] == 'externe':
            qs = qs.filter(patient__categorie_malade__isnull=True)
        elif filtres['categorie'].isdigit():
            qs = qs.filter(patient__categorie_malade_id=filtres['categorie'])
    if filtres['produit_id']:
        qs = qs.filter(article_id=filtres['produit_id'])

    lignes = []
    resume = {}
    total_usd = 0.0
    total_cdf = 0.0
    for conso in qs.order_by('date', 'id'):
        usd, cdf = _prix_ligne(conso, taux)
        quantite = (float(conso.quantite_sortie)
                    if conso.statut == 'VALIDEE'
                    and conso.quantite_sortie is not None
                    else float(conso.quantite or 0))
        valeur_usd = quantite * usd
        valeur_cdf = quantite * cdf
        total_usd += valeur_usd
        total_cdf += valeur_cdf
        produit = (conso.article.designation if conso.article else '—')
        conditionnement = (conso.emballage.designation
                           if conso.emballage else '—')
        cle = (conso.article_id, conso.emballage_id)
        ligne_resume = resume.setdefault(cle, {
            'produit': produit, 'conditionnement': conditionnement,
            'quantite': 0.0, 'sortie': 0.0,
            'valeur_usd': 0.0, 'valeur_cdf': 0.0,
        })
        ligne_resume['quantite'] += float(conso.quantite or 0)
        ligne_resume['sortie'] += (float(conso.quantite_sortie or 0)
                                   if conso.statut == 'VALIDEE' else 0.0)
        ligne_resume['valeur_usd'] += valeur_usd
        ligne_resume['valeur_cdf'] += valeur_cdf

        lignes.append({
            'date': _date_heure(conso.date),
            'reference': conso.reference or '—',
            'patient': conso.patient.nom if conso.patient else '—',
            'patient_ou_consultation_local': conso.patient_ou_consultation_local,
            'site': (conso.sirccussal.designation
                     if conso.sirccussal else '—'),
            'categorie': (conso.patient.categorie_affichage
                          if conso.patient else '—'),
            'consultation': conso.consultation_id or '—',
            'medecin': ('Dr ' + conso.medecin_prescripteur.Nom
                        if conso.medecin_prescripteur else '—'),
            'agent': _nom(conso.user),
            'produit': produit,
            'conditionnement': conditionnement,
            'quantite': float(conso.quantite or 0),
            'quantite_sortie': (float(conso.quantite_sortie)
                                if conso.quantite_sortie is not None else None),
            'statut': libelles_statut.get(conso.statut, conso.statut),
            'valeur_usd': valeur_usd,
            'valeur_cdf': valeur_cdf,
        })

    return {
        'lignes': lignes,
        'resume': sorted(resume.values(), key=lambda l: l['produit']),
        'totaux': {'quantite': sum(l['quantite'] for l in lignes),
                   'valeur_usd': total_usd, 'valeur_cdf': total_cdf},
        'medecins': medecins,
        'agents': agents,
        'patients': patients,
        'sites': sites,
        'consultations': consultations,
        'categories': categories,
        'produits': produits,
        'filtres': filtres,
        'taux': taux,
        'labels': {
            'medecin': next((('Dr ' + m['medecin_prescripteur__Nom'])
                             for m in medecins
                             if str(m['medecin_prescripteur_id'])
                             == str(filtres['medecin_id'])), 'Tous'),
            'agent': next(((_nom_from_dict(a)) for a in agents
                           if str(a['user_id']) == str(filtres['agent_id'])),
                          'Tous'),
            'patient': next((p['patient__nom'] for p in patients
                             if str(p['patient_id'])
                             == str(filtres['patient_id'])), 'Tous'),
            'site': next((s['sirccussal__designation'] for s in sites
                          if str(s['sirccussal_id']) == str(filtres['site_id'])),
                         'Tous'),
            'consultation': next((c['consultation__numeFiche'] for c in consultations
                                  if str(c['consultation_id'])
                                  == str(filtres['consultation_id'])), 'Toutes'),
            'categorie': next((c.designation for c in categories
                               if str(c.id) == str(filtres['categorie'])),
                              'Externe / sans catégorie'
                              if filtres['categorie'] == 'externe' else 'Toutes'),
            'produit': next((p.designation for p in produits
                             if str(p.article) == str(filtres['produit_id'])),
                            'Tous'),
            'periode': (
                ('du %s au %s' % (filtres['debut'].strftime('%d/%m/%Y'),
                                  filtres['fin'].strftime('%d/%m/%Y')))
                if filtres['debut'] and filtres['fin']
                else ('depuis le %s' % filtres['debut'].strftime('%d/%m/%Y')
                      if filtres['debut'] else
                      ("jusqu'au %s" % filtres['fin'].strftime('%d/%m/%Y')
                       if filtres['fin'] else 'toutes les dates'))),
        },
        'query_string': request.GET.urlencode(),
    }


def _nom_from_dict(ligne):
    return (' '.join(x for x in (ligne['user__first_name'],
                                 ligne['user__last_name']) if x)
            or ligne['user__username'] or '—')


def _montant(valeur, devise):
    return '%s %s' % (format(float(valeur or 0), ',.2f'), devise)


def generer_rapport_pdf(rapport, request):
    base = styles_de_base()
    titre = ParagraphStyle('ConsoTitre', parent=base['TitreDocument'],
                           fontSize=14, leading=17, alignment=TA_CENTER)
    meta = ParagraphStyle('ConsoMeta', parent=base['Normal'],
                          fontName='Helvetica', fontSize=8, leading=11)
    section = ParagraphStyle('ConsoSection', parent=base['SousTitre'],
                             fontSize=10, leading=13)
    petit = ParagraphStyle('ConsoPetit', parent=base['Normal'],
                           fontName='Helvetica', fontSize=6.6, leading=8)
    petit_b = ParagraphStyle('ConsoPetitB', parent=petit,
                             fontName='Helvetica-Bold')
    droit = ParagraphStyle('ConsoDroit', parent=petit, alignment=TA_RIGHT)
    droit_b = ParagraphStyle('ConsoDroitB', parent=petit_b,
                             alignment=TA_RIGHT)

    # 6 colonnes utiles : le rapport tient en PORTRAIT (règle commune).
    pagesize = A4
    largeur = pagesize[0] - 2.4 * cm
    labels = rapport['labels']
    story = [
        Paragraph(TITRE, titre), Spacer(1, 6),
        Paragraph('Période : <b>%s</b> — Médecin : <b>%s</b> — Agent : '
                  '<b>%s</b>' % (
                      escape(labels['periode']), escape(labels['medecin']),
                      escape(labels['agent'])), meta),
        Paragraph('Patient : <b>%s</b> — Site : <b>%s</b> — Consultation : '
                  '<b>%s</b> — Catégorie : <b>%s</b> — Produit : <b>%s</b>' % (
                      escape(labels['patient']), escape(labels.get('site', 'Tous')),
                      escape(labels.get('consultation', 'Toutes')),
                      escape(labels['categorie']),
                      escape(labels['produit'])), meta),
        Paragraph('Généré le %s par <b>%s</b>' % (
            escape(datetime.now().strftime('%d/%m/%Y à %H:%M')),
            escape(request.user.get_full_name() or request.user.username)),
            meta),
        Spacer(1, 8),
        Paragraph('SYNTHÈSE PAR PRODUIT', section),
    ]

    entetes = ['Produit', 'Conditionnement', 'Qté déclarée', 'Qté sortie',
               'Valeur USD', 'Valeur CDF']
    donnees = [[_p(h, petit_b) for h in entetes]]
    for ligne in rapport['resume']:
        donnees.append([
            _p(ligne['produit'], petit),
            _p(ligne['conditionnement'], petit),
            _p('%g' % ligne['quantite'], droit),
            _p('%g' % ligne['sortie'], droit),
            _p(_montant(ligne['valeur_usd'], 'USD'), droit),
            _p(_montant(ligne['valeur_cdf'], 'CDF'), droit),
        ])
    if len(donnees) == 1:
        donnees.append([_p('Aucune consommation pour ces filtres.', petit)] +
                       [_p('', petit)] * 5)
    donnees.append([
        _p('TOTAL', petit_b), _p('', petit),
        _p('%g' % rapport['totaux']['quantite'], droit_b),
        _p('', petit),
        _p(_montant(rapport['totaux']['valeur_usd'], 'USD'), droit_b),
        _p(_montant(rapport['totaux']['valeur_cdf'], 'CDF'), droit_b),
    ])
    table = Table(donnees, colWidths=[largeur * r for r in
                                      [0.30, 0.18, 0.12, 0.12, 0.14, 0.14]],
                  repeatRows=1)
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#DDE3EA')),
        ('GRID', (0, 0), (-1, -1), 0.35, colors.HexColor('#9AA5B1')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#EEF1F5')),
        ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
    ]))
    story += [table, Spacer(1, 8),
              Paragraph('DÉTAIL DES CONSOMMATIONS', section)]

    det_entetes = ['Date', 'Référence', 'Patient / Consultation-Local',
                   'Catégorie', 'Médecin prescripteur', 'Déclaré par',
                   'Produit', 'Conditionnement', 'Qté', 'Statut',
                   'Valeur USD', 'Valeur CDF']
    det = [[_p(h, petit_b) for h in det_entetes]]
    for ligne in rapport['lignes']:
        det.append([
            _p(ligne['date'], petit),
            _p(ligne['reference'], petit),
            _p(ligne.get('patient_ou_consultation_local') or '—', petit),
            _p(ligne['categorie'], petit),
            _p(ligne['medecin'], petit),
            _p(ligne['agent'], petit),
            _p(ligne['produit'], petit),
            _p(ligne['conditionnement'], petit),
            _p('%g' % ligne['quantite'], droit),
            _p(ligne['statut'], petit),
            _p(_montant(ligne['valeur_usd'], 'USD'), droit),
            _p(_montant(ligne['valeur_cdf'], 'CDF'), droit),
        ])
    if len(det) == 1:
        det.append([_p('Aucune consommation pour ces filtres.', petit)] +
                   [_p('', petit)] * (len(det_entetes) - 1))
    detail = Table(det, colWidths=[largeur * r for r in
                                   [0.07, 0.07, 0.16, 0.07, 0.09,
                                    0.08, 0.11, 0.07, 0.04, 0.06, 0.09,
                                    0.09]], repeatRows=1)
    detail.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#DDE3EA')),
        ('GRID', (0, 0), (-1, -1), 0.3, colors.HexColor('#9AA5B1')),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('TOPPADDING', (0, 0), (-1, -1), 1.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 1.5),
        ('LEFTPADDING', (0, 0), (-1, -1), 2),
        ('RIGHTPADDING', (0, 0), (-1, -1), 2),
    ]))
    story.append(detail)

    succursale = getattr(request.user, 'surcu', None)
    logo = logo_de(succursale)
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=pagesize,
        leftMargin=1.2 * cm, rightMargin=1.2 * cm,
        topMargin=marge_haute(), bottomMargin=3.4 * cm,
        pageCompression=0, title=TITRE,
        author=request.user.get_full_name() or request.user.username,
    )

    def entete_pied(canvas, document):
        dessiner_entete_et_pied(
            canvas, document, succursale, logo=logo,
            mention='Rapport des consommations — Pharmacie')

    doc.build(story, onFirstPage=entete_pied, onLaterPages=entete_pied)
    return buffer.getvalue()
