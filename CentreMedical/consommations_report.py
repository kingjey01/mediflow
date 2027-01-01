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

from gestionstock.models import Fmvts, Farticle, Flocation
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
          .filter(statut='VALIDEE', annulee=False)
          .select_related('patient', 'patient__categorie_malade',
                          'consultation', 'consultation__medecin',
                          'consultation__patient', 'consultation__patient__categorie_malade',
                          'passage', 'passage__consultation',
                          'passage__patient', 'passage__patient__categorie_malade',
                          'transfert', 'transfert__service', 'mouvement',
                          'medecin_prescripteur', 'user', 'article',
                          'emballage', 'sirccussal'))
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
    """Prix d'ACHAT unitaire historique (USD, CDF) de la consommation.

    Priorité au mouvement de stock de sortie créé à la validation, qui porte
    le prix d'achat figé au moment de l'opération ; puis dernière entrée de
    stock connue ; puis prix d'achat courant du produit. Le prix de vente n'est
    jamais utilisé.
    """
    mvt = getattr(conso, 'mouvement', None)
    prix = float(getattr(mvt, 'prix_achat', 0) or 0) if mvt is not None else 0.0
    devise = (getattr(mvt, 'devise', '') or 'USD').strip().upper() if mvt else 'USD'
    if prix <= 0:
        article = conso.article
        entree = None
        if article is not None:
            qs = Fmvts.objects.filter(article=article,
                                      prix_achat__gt=0).exclude(prix_achat__isnull=True)
            if conso.emballage_id:
                qs = qs.filter(emballage_id=conso.emballage_id)
            entree = qs.order_by('-datemvt', '-mvt').first()
        if entree is not None:
            prix = float(entree.prix_achat or 0)
            devise = (entree.devise or 'USD').strip().upper()
        elif article is not None:
            usd_art = float(article.prix_achat or 0)
            cdf_art = float(article.prix_achat_cdf or 0)
            if usd_art > 0:
                prix, devise = usd_art, 'USD'
            elif cdf_art > 0:
                prix, devise = cdf_art, 'FC'
            else:
                return 0.0, 0.0
        else:
            return 0.0, 0.0
    if devise in ('FC', 'CDF'):
        return (prix / taux if taux else 0.0), prix
    usd = prix
    return usd, (usd * taux if taux else 0.0)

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

def _appliquer_filtres(qs, filtres):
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
    return qs


def _categorie_conso(conso):
    patient = conso.patient
    if patient is None and conso.consultation_id:
        patient = conso.consultation.patient
    if patient is None and conso.passage_id:
        patient = conso.passage.patient
    if patient is not None and patient.categorie_malade is not None:
        return patient.categorie_malade.designation or 'Non renseignée'
    return 'Non renseignée'




def _nombre(valeur):
    try:
        v = float(valeur or 0)
    except (TypeError, ValueError):
        return '0'
    if abs(v - round(v)) < 0.0001:
        return '%d' % int(round(v))
    return ('%.3f' % v).rstrip('0').rstrip('.')


def labels_filtres(filtres, request):
    from .models import Patient, Medecin, Consultation
    from parametrage.models import Sirccussal
    medecin = Medecin.objects.filter(pk=filtres.get('medecin_id')).first() if filtres.get('medecin_id') else None
    agent = None
    if filtres.get('agent_id'):
        agent = CustomUser.objects.filter(pk=filtres['agent_id']).first() if False else None
    from django.contrib.auth import get_user_model
    User = get_user_model()
    if filtres.get('agent_id'):
        agent = User.objects.filter(pk=filtres['agent_id']).first()
    patient = Patient.objects.filter(pk=filtres['patient_id']).first() if filtres.get('patient_id') else None
    categorie = CategorieMalade.objects.filter(pk=filtres['categorie']).first() if str(filtres.get('categorie') or '').isdigit() else None
    produit = Farticle.objects.filter(article=filtres['produit_id']).first() if filtres.get('produit_id') else None
    site_obj = Sirccussal.objects.filter(pk=filtres['site_id']).first() if filtres.get('site_id') else None
    consult_obj = Consultation.objects.filter(pk=filtres['consultation_id']).first() if filtres.get('consultation_id') else None
    return {
        'periode': ('du %s au %s' % (filtres['debut'].strftime('%d/%m/%Y'), filtres['fin'].strftime('%d/%m/%Y'))
                    if filtres.get('debut') and filtres.get('fin') else 'Toutes dates'),
        'medecin': ('Dr ' + medecin.Nom) if medecin else 'Tous',
        'agent': _nom(agent), 'patient': patient.nom if patient else 'Tous',
        'site': site_obj.designation if site_obj else 'Tous',
        'consultation': (consult_obj.numero_fiche_affiche or ('#%s' % consult_obj.pk)) if consult_obj else 'Toutes',
        'categorie': (categorie.designation if categorie else
                      ('Externe / sans catégorie' if filtres.get('categorie') == 'externe' else 'Toutes')),
        'produit': produit.designation if produit else 'Tous',
    }


def construire_synthese(request):
    """Synthèse financière des consommations validées, avec les mêmes filtres."""
    filtres = lire_filtres(request)
    taux = _taux(request)
    qs = _appliquer_filtres(_scope(request), filtres).order_by('date', 'id')
    produits = {}
    categories = {}
    matrice = {}
    total_qte = total_usd = total_cdf = 0.0
    for conso in qs:
        usd_u, cdf_u = _prix_ligne(conso, taux)
        qte = float(conso.quantite_sortie if conso.quantite_sortie is not None else (conso.quantite or 0))
        if qte <= 0:
            continue
        val_usd = qte * usd_u
        val_cdf = qte * cdf_u
        nom = conso.article.designation if conso.article else '—'
        cle_p = conso.article_id or nom
        p = produits.setdefault(cle_p, {'produit': nom, 'quantite': 0.0,
                                        'valeur_usd': 0.0, 'valeur_cdf': 0.0,
                                        'prix_achat_usd': usd_u})
        p['quantite'] += qte
        p['valeur_usd'] += val_usd
        p['valeur_cdf'] += val_cdf
        cat = _categorie_conso(conso)
        c = categories.setdefault(cat, {'categorie': cat, 'quantite': 0.0,
                                        'valeur_usd': 0.0, 'valeur_cdf': 0.0})
        c['quantite'] += qte; c['valeur_usd'] += val_usd; c['valeur_cdf'] += val_cdf
        m = matrice.setdefault(nom, {'produit': nom, 'categories': {}, 'quantite': 0.0,
                                     'valeur_usd': 0.0, 'valeur_cdf': 0.0})
        mc = m['categories'].setdefault(cat, {'quantite': 0.0, 'valeur_usd': 0.0, 'valeur_cdf': 0.0})
        mc['quantite'] += qte; mc['valeur_usd'] += val_usd; mc['valeur_cdf'] += val_cdf
        m['quantite'] += qte; m['valeur_usd'] += val_usd; m['valeur_cdf'] += val_cdf
        total_qte += qte; total_usd += val_usd; total_cdf += val_cdf
    lignes_produits = []
    for p in sorted(produits.values(), key=lambda x: x['produit'].lower()):
        p['prix_achat_usd'] = (p['valeur_usd'] / p['quantite']) if p['quantite'] else 0.0
        lignes_produits.append(p)
    categories_list = sorted(categories.values(), key=lambda x: x['categorie'].lower())
    noms_categories = [c['categorie'] for c in categories_list]
    matrice_list = []
    for m in sorted(matrice.values(), key=lambda x: x['produit'].lower()):
        m['par_categorie'] = [m['categories'].get(cat, {'quantite': 0.0, 'valeur_usd': 0.0, 'valeur_cdf': 0.0})
                              for cat in noms_categories]
        matrice_list.append(m)
    matrice_longue = []
    for m in matrice_list:
        for cat in noms_categories:
            v = m['categories'].get(cat, {'quantite': 0.0, 'valeur_usd': 0.0, 'valeur_cdf': 0.0})
            if v['quantite'] or v['valeur_usd'] or v['valeur_cdf']:
                matrice_longue.append({'produit': m['produit'], 'categorie': cat,
                                       'quantite': v['quantite'], 'valeur_usd': v['valeur_usd'],
                                       'valeur_cdf': v['valeur_cdf']})
    return {
        'filtres': filtres, 'labels': labels_filtres(filtres, request),
        'produits': lignes_produits, 'categories': categories_list,
        'matrice': matrice_list, 'matrice_longue': matrice_longue,
        'noms_categories': noms_categories,
        'total': {'quantite': total_qte, 'valeur_usd': total_usd, 'valeur_cdf': total_cdf},
        'taux': taux, 'query_string': request.GET.urlencode(),
    }


def generer_synthese_pdf(rapport, request):
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.units import cm
    from io import BytesIO
    base = styles_de_base()
    titre = ParagraphStyle('SynTitre', parent=base['TitreDocument'], fontSize=12, alignment=TA_CENTER)
    meta = ParagraphStyle('SynMeta', parent=base['Normal'], fontName='Helvetica', fontSize=7.5, leading=10)
    petit = ParagraphStyle('SynPetit', parent=base['Normal'], fontName='Helvetica', fontSize=7, leading=9)
    petit_b = ParagraphStyle('SynPetitB', parent=petit, fontName='Helvetica-Bold')
    droit = ParagraphStyle('SynDroit', parent=petit, alignment=TA_RIGHT)
    labels = rapport['labels']
    buf = BytesIO()
    pagesize = A4 if len(rapport['noms_categories']) <= 3 else landscape(A4)
    largeur = pagesize[0] - 2.2 * cm
    story = [Paragraph('SYNTHÈSE CONSOMMATION — PRODUITS PHARMACEUTIQUES', titre), Spacer(1, 5),
             Paragraph('Période : <b>%s</b> — Médecin : <b>%s</b> — Agent : <b>%s</b> — Patient : <b>%s</b>' % (
                 escape(labels['periode']), escape(labels['medecin']), escape(labels['agent']),
                 escape(labels['patient'])), meta),
             Paragraph('Site : <b>%s</b> — Consultation : <b>%s</b> — Catégorie : <b>%s</b> — Produit : <b>%s</b> — Taux : <b>%s</b>' % (
                 escape(labels.get('site', 'Tous')), escape(labels.get('consultation', 'Toutes')),
                 escape(labels['categorie']), escape(labels['produit']),
                 ('%g' % rapport['taux']) if rapport['taux'] else 'non disponible'), meta), Spacer(1, 8)]
    # 1. par produit
    story.append(Paragraph('1. SYNTHÈSE PAR PRODUIT', petit_b))
    entetes = ['N°', 'Produit', "Prix d'achat unitaire USD", 'Quantité totale', 'Valeur USD', 'Valeur CDF']
    data = [[Paragraph(h, petit_b) for h in entetes]]
    for i, p in enumerate(rapport['produits'], 1):
        data.append([Paragraph(str(i), petit), Paragraph(escape(p['produit']), petit),
                     Paragraph('%.2f' % p['prix_achat_usd'], droit),
                     Paragraph(_nombre(p['quantite']), droit),
                     Paragraph('%.2f' % p['valeur_usd'], droit),
                     Paragraph('%.2f' % p['valeur_cdf'], droit)])
    if len(data) == 1:
        data.append([Paragraph('Aucune consommation validée.', petit)] + [Paragraph('', petit)] * 5)
    data.append([Paragraph('TOTAL', petit_b), Paragraph('', petit), Paragraph('', petit),
                 Paragraph(_nombre(rapport['total']['quantite']), droit),
                 Paragraph('%.2f' % rapport['total']['valeur_usd'], droit),
                 Paragraph('%.2f' % rapport['total']['valeur_cdf'], droit)])
    t = Table(data, colWidths=[largeur * r for r in [0.05, 0.31, 0.14, 0.16, 0.17, 0.17]], repeatRows=1)
    t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#DDE3EA')),
                           ('GRID', (0, 0), (-1, -1), .3, colors.HexColor('#9AA5B1')),
                           ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#EEF1F5'))]))
    story += [t, Spacer(1, 9)]
    # 2. par catégorie et produit
    story.append(Paragraph('2. PRODUITS CONSOMMÉS PAR CATÉGORIE DE PATIENTS', petit_b))
    if rapport['noms_categories']:
        cols = ['Produit'] + rapport['noms_categories'] + ['Total']
        data2 = [[Paragraph(h, petit_b) for h in cols]]
        for m in rapport['matrice']:
            row = [Paragraph(escape(m['produit']), petit)]
            for cat in rapport['noms_categories']:
                v = m['categories'].get(cat, {'quantite': 0})
                row.append(Paragraph(_nombre(v['quantite']), droit))
            row.append(Paragraph(_nombre(m['quantite']), droit))
            data2.append(row)
        width = largeur / max(1, len(cols))
        t2 = Table(data2, colWidths=[width] * len(cols), repeatRows=1)
        t2.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#DDE3EA')),
                                ('GRID', (0, 0), (-1, -1), .3, colors.HexColor('#9AA5B1'))]))
        story += [t2, Spacer(1, 9)]
        # valeurs par catégorie (USD/CDF)
        data2b = [[Paragraph(h, petit_b) for h in ['Produit'] + ['%s USD' % c for c in rapport['noms_categories']] + ['Total USD']]]
        for m in rapport['matrice']:
            row = [Paragraph(escape(m['produit']), petit)]
            for cat in rapport['noms_categories']:
                v = m['categories'].get(cat, {'valeur_usd': 0})
                row.append(Paragraph('%.2f' % v['valeur_usd'], droit))
            row.append(Paragraph('%.2f' % m['valeur_usd'], droit))
            data2b.append(row)
        t2b = Table(data2b, colWidths=[width] * len(cols), repeatRows=1)
        t2b.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#DDE3EA')),
                                 ('GRID', (0, 0), (-1, -1), .3, colors.HexColor('#9AA5B1'))]))
        story += [t2b, Spacer(1, 9)]
    # 3. récapitulatif par catégorie
    story.append(Paragraph('3. RÉCAPITULATIF GÉNÉRAL PAR CATÉGORIE DE PATIENTS', petit_b))
    data3 = [[Paragraph(h, petit_b) for h in ['N°', 'Catégorie de patients', 'Quantité totale', 'Valeur USD', 'Valeur CDF']]]
    for i, c in enumerate(rapport['categories'], 1):
        data3.append([Paragraph(str(i), petit), Paragraph(escape(c['categorie']), petit),
                      Paragraph(_nombre(c['quantite']), droit), Paragraph('%.2f' % c['valeur_usd'], droit),
                      Paragraph('%.2f' % c['valeur_cdf'], droit)])
    data3.append([Paragraph('TOTAL GÉNÉRAL', petit_b), Paragraph('', petit),
                  Paragraph(_nombre(rapport['total']['quantite']), droit),
                  Paragraph('%.2f' % rapport['total']['valeur_usd'], droit),
                  Paragraph('%.2f' % rapport['total']['valeur_cdf'], droit)])
    t3 = Table(data3, colWidths=[largeur * r for r in [0.07, 0.33, 0.18, 0.21, 0.21]], repeatRows=1)
    t3.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#DDE3EA')),
                            ('GRID', (0, 0), (-1, -1), .3, colors.HexColor('#9AA5B1')),
                            ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#EEF1F5'))]))
    story += [t3, Spacer(1, 9),
              Paragraph('4. TOTAL GÉNÉRAL : <b>%s</b> unités — <b>%.2f USD</b> — <b>%.2f CDF</b>' % (
                  _nombre(rapport['total']['quantite']),
                  rapport['total']['valeur_usd'], rapport['total']['valeur_cdf']), meta)]
    succursale = getattr(request.user, 'surcu', None)
    doc = SimpleDocTemplate(buf, pagesize=pagesize, leftMargin=1.1 * cm, rightMargin=1.1 * cm,
                            topMargin=marge_haute(), bottomMargin=3.4 * cm, title='Synthèse consommation')
    def entete(canvas, document):
        dessiner_entete_et_pied(canvas, document, succursale, logo=logo_de(succursale),
                                mention='Synthèse consommation — Pharmacie')
    doc.build(story, onFirstPage=entete, onLaterPages=entete)
    return buf.getvalue()


def generer_synthese_excel(rapport, request):
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook(); ws = wb.active; ws.title = 'Synthèse consommation'
    ws.append(['SYNTHÈSE CONSOMMATION — PRODUITS PHARMACEUTIQUES']); ws.cell(1, 1).font = Font(bold=True, size=13)
    labels = rapport['labels']
    ws.append(['Période', labels['periode'], 'Médecin', labels['medecin'], 'Agent', labels['agent']])
    ws.append(['Patient', labels['patient'], 'Site', labels.get('site', 'Tous'), 'Catégorie', labels['categorie']])
    ws.append(['Produit', labels['produit'], 'Taux CDF', rapport['taux'] or 'non disponible'])
    ws.append([])
    ws.append(['1. SYNTHÈSE PAR PRODUIT']); ws.cell(ws.max_row, 1).font = Font(bold=True)
    ws.append(['N°', 'Produit', "Prix d'achat unitaire USD", 'Quantité totale', 'Valeur USD', 'Valeur CDF'])
    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True); cell.fill = PatternFill('solid', fgColor='DDE3EA')
    for i, p in enumerate(rapport['produits'], 1):
        ws.append([i, p['produit'], round(p['prix_achat_usd'], 2), p['quantite'], round(p['valeur_usd'], 2), round(p['valeur_cdf'], 2)])
    ws.append(['', 'TOTAL', '', rapport['total']['quantite'], round(rapport['total']['valeur_usd'], 2), round(rapport['total']['valeur_cdf'], 2)])
    ws.append([])
    ws.append(['2. PRODUITS CONSOMMÉS PAR CATÉGORIE'])
    ws.append(['Produit'] + rapport['noms_categories'] + ['Total quantité'])
    for m in rapport['matrice']:
        ws.append([m['produit']] + [m['categories'].get(c, {'quantite': 0})['quantite'] for c in rapport['noms_categories']] + [m['quantite']])
    ws.append([])
    ws.append(['Valeurs USD par catégorie'])
    ws.append(['Produit'] + ['%s USD' % c for c in rapport['noms_categories']] + ['Total USD'])
    for m in rapport['matrice']:
        ws.append([m['produit']] + [round(m['categories'].get(c, {'valeur_usd': 0})['valeur_usd'], 2) for c in rapport['noms_categories']] + [round(m['valeur_usd'], 2)])
    ws.append([])
    ws.append(['3. RÉCAPITULATIF GÉNÉRAL PAR CATÉGORIE'])
    ws.append(['N°', 'Catégorie de patients', 'Quantité totale', 'Valeur USD', 'Valeur CDF'])
    for i, c in enumerate(rapport['categories'], 1):
        ws.append([i, c['categorie'], c['quantite'], round(c['valeur_usd'], 2), round(c['valeur_cdf'], 2)])
    ws.append(['', 'TOTAL GÉNÉRAL', rapport['total']['quantite'], round(rapport['total']['valeur_usd'], 2), round(rapport['total']['valeur_cdf'], 2)])
    buf = BytesIO(); wb.save(buf); return buf.getvalue()
