# -*- coding: utf-8 -*-
"""RAPPORTS DE SERVICE — LABORATOIRE ET IMAGERIE (tâche 159).

Un seul moteur pour les deux services. Il lit les demandes d'examen réelles
(`ExamEffectuez`), jamais une table de synthèse parallèle. Les trois grandeurs
restent distinctes, comme dans les tableaux de bord :

  * une DEMANDE est une ligne d'examen créée sur une période ;
  * un EXAMEN RÉALISÉ est une demande validée avec un résultat, hors annulation ;
  * une RECETTE est la somme des prix FIGÉS (`prix_applique`) des examens
    réalisés — jamais une estimation au tarif courant.

Les filtres sont ceux de la page : période, origine (interne/externe) et
catégorie de patient. Ils s'appliquent AVANT tout calcul, et les mêmes
fonctions servent l'écran et le PDF : les deux ne peuvent pas diverger.
"""
from datetime import datetime

from django.db.models import (Case, Count, ExpressionWrapper, F, FloatField,
                              OuterRef, Q, Subquery, Sum, Value, When)
from django.db.models.functions import Coalesce, NullIf, TruncDate
from django.http import HttpResponse
from django.shortcuts import render
from django.contrib.auth.decorators import login_required

from gestionstock.models import Farticle, Fmvts
from parametrage.models import succursales_accessibles

from .models import (Caisse, CategorieMalade, ConsommationAccessoire,
                     ExamEffectuez)

MOTIF_ANNULE = 'EXAMEN_ANNULE'
from .rapport_theme import (dessiner_entete_et_pied, marge_haute,
                            styles_de_base)
from .report_logo import logo_de

FAMILLES = {
    'LABORATOIRE': {
        'titre': 'Rapport — Laboratoire',
        'sous_titre': 'Activité, examens et recettes du laboratoire',
        'url_page': 'centremedical:rapport_service_labo',
        'url_pdf': 'centremedical:rapport_service_labo_pdf',
        'location': 'LABORATOIRE',
    },
    'IMAGERIE': {
        'titre': 'Rapport — Imagerie',
        'sous_titre': 'Activité, examens et recettes de l’imagerie',
        'url_page': 'centremedical:rapport_service_imagerie',
        'url_pdf': 'centremedical:rapport_service_imagerie_pdf',
        'location': 'IMAGERIE',
    },
}

ORIGINES = (('INTERNE', 'Interne'), ('EXTERNE', 'Externe'))


# ---------------------------------------------------------------------------
# Périmètre et filtres
# ---------------------------------------------------------------------------

def _succursales(user):
    return succursales_accessibles(user)


def _filtre_societe(qs, user, champ='sirccussal'):
    if getattr(user, 'surcu_id', None):
        return qs.filter(
            Q(**{champ + '__in': _succursales(user)})
            | Q(**{champ + '__isnull': True}))
    return qs


def _date_param(valeur):
    try:
        return datetime.strptime((valeur or '').strip(), '%Y-%m-%d').date()
    except (TypeError, ValueError):
        return None


def _filtres(request):
    """Filtres communs à l'écran et au PDF, lus UNE seule fois."""
    aujourdhui = datetime.now().date()
    debut = _date_param(request.GET.get('date_debut'))
    fin = _date_param(request.GET.get('date_fin'))
    if debut is None:
        debut = aujourdhui.replace(day=1)
    if fin is None:
        fin = aujourdhui
    if debut > fin:
        debut, fin = fin, debut
    origine = (request.GET.get('origine') or '').strip().upper()
    if origine not in ('INTERNE', 'EXTERNE'):
        origine = ''
    categorie = (request.GET.get('categorie') or '').strip()
    if categorie not in ('none', '') and not categorie.isdigit():
        categorie = ''
    return {
        'date_debut': debut,
        'date_fin': fin,
        'origine': origine,
        'categorie': categorie,
    }


def _options_categories(user):
    qs = CategorieMalade.objects.all()
    if getattr(user, 'surcu_id', None):
        qs = qs.filter(
            Q(sirccussal__in=_succursales(user))
            | Q(sirccussal__isnull=True))
    return (qs.exclude(designation__isnull=True)
            .exclude(designation='')
            .order_by('designation')
            .values('id', 'designation'))


def _appliquer_categorie(qs, categorie, prefixe='patient'):
    if not categorie:
        return qs
    champ = '%s__categorie_malade' % prefixe
    if categorie == 'none':
        return qs.filter(**{champ + '__isnull': True})
    return qs.filter(**{champ + '_id': int(categorie)})


def _annotate_prix(qs):
    """Ajoute le prix effectif et sa devise, sans réécrire l'historique.

    `prix_applique` est prioritaire s'il est strictement positif. Les demandes
    d'imagerie antérieures au figement du prix ont `prix_applique = NULL` : on
    utilise alors le prix du catalogue de l'examen. Un prix nul n'est jamais
    retenu comme un vrai tarif.
    """
    prix = Coalesce(NullIf('prix_applique', Value(0.0)),
                    'examen__prix', Value(0.0))
    devise_usd = (Q(examen__devise__isnull=True)
                  | Q(examen__devise='') | Q(examen__devise='USD'))
    devise_cdf = Q(examen__devise='FC') | Q(examen__devise='CDF')
    # TAUX HISTORIQUE : d'abord le taux figé sur la demande, puis le taux
    # effectivement porté par une opération de caisse liée à cet examen.
    # Si aucun des deux n'existe, le CDF reste inconnu — il n'est pas inventé.
    taux_caisse = (Caisse.objects
                   .filter(reference__examen=OuterRef('pk'))
                   .order_by('-date_mouvement')
                   .values('taux_jour')[:1])
    qs = qs.annotate(
        _taux_effectif=Coalesce(
            NullIf('taux_applique', Value(0.0)),
            Subquery(taux_caisse, output_field=FloatField()),
            Value(0.0), output_field=FloatField()))
    return qs.annotate(
        _prix_effectif=prix,
        _prix_usd=Case(
            When(devise_usd, then=prix),
            default=Value(0.0), output_field=FloatField()),
        _prix_cdf=Case(
            When(devise_cdf, then=prix),
            When(devise_usd & Q(_taux_effectif__gt=0),
                 then=ExpressionWrapper(prix * F('_taux_effectif'),
                                        output_field=FloatField())),
            default=Value(0.0), output_field=FloatField()),
        _cdf_indisponible=Case(
            When(devise_usd & Q(_taux_effectif__lte=0),
                 then=Value(1)),
            default=Value(0), output_field=FloatField()),
    )


def resume_financier(qs, date_debut=None, date_fin=None):
    """Résumé financier réutilisable par les tableaux de bord.

    `qs` contient les examens réellement effectués. Aucun nom de patient n'est
    renvoyé : uniquement des totaux et des catégories.
    """
    qs = _annotate_prix(qs)
    ids = list(qs.values_list('id', flat=True))
    caisses = Caisse.objects.filter(
        type_operation='ENTREE', reference__examen_id__in=ids)
    if date_debut is not None:
        caisses = caisses.filter(date_op__gte=date_debut)
    if date_fin is not None:
        caisses = caisses.filter(date_op__lte=date_fin)
    enc_par_examen = {}
    for caisse in caisses.order_by('date_mouvement'):
        eid = caisse.reference.examen_id if caisse.reference else None
        if not eid:
            continue
        enc = enc_par_examen.setdefault(eid, {'usd': 0.0, 'cdf': 0.0})
        enc['usd'] += float(caisse.montant_dollars or 0)
        enc['cdf'] += float(caisse.montant_francs or 0)

    totaux = qs.aggregate(
        usd=Sum('_prix_usd'), cdf=Sum('_prix_cdf'),
        cdf_indisponible=Sum('_cdf_indisponible'))
    patients = qs.values('patient_id').distinct().count()
    categories = []
    index_categories = {}
    for ligne in (qs.values('id', 'patient_id',
                            'patient__categorie_malade__designation',
                            'patient__statut', '_prix_usd', '_prix_cdf',
                            '_cdf_indisponible')):
        label = _libelle_categorie(
            ligne['patient__categorie_malade__designation']
            or ligne['patient__statut'])
        cat = index_categories.get(label)
        if cat is None:
            cat = {
                'label': label, 'patient_ids': set(), 'realises': 0,
                'montant_usd': 0.0, 'montant_cdf': 0.0,
                'encaisse_usd': 0.0, 'encaisse_cdf': 0.0,
                'cdf_indisponible': 0,
            }
            index_categories[label] = cat
            categories.append(cat)
        if ligne['patient_id']:
            cat['patient_ids'].add(ligne['patient_id'])
        cat['realises'] += 1
        cat['montant_usd'] += float(ligne['_prix_usd'] or 0)
        cat['montant_cdf'] += float(ligne['_prix_cdf'] or 0)
        cat['cdf_indisponible'] += int(ligne['_cdf_indisponible'] or 0)
        enc = enc_par_examen.get(ligne['id'], {})
        cat['encaisse_usd'] += enc.get('usd', 0.0)
        cat['encaisse_cdf'] += enc.get('cdf', 0.0)
    for cat in categories:
        cat['patients'] = len(cat.pop('patient_ids'))
        cat['impaye_usd'] = max(0.0, cat['montant_usd'] - cat['encaisse_usd'])
        cat['impaye_cdf'] = max(0.0, cat['montant_cdf'] - cat['encaisse_cdf'])
    categories.sort(key=lambda c: (-c['realises'], c['label']))
    enc_usd = sum(v['usd'] for v in enc_par_examen.values())
    enc_cdf = sum(v['cdf'] for v in enc_par_examen.values())
    fact_usd = float(totaux['usd'] or 0)
    fact_cdf = float(totaux['cdf'] or 0)
    return {
        'patients': patients,
        'realises': qs.count(),
        'facture_usd': fact_usd,
        'facture_cdf': fact_cdf,
        'encaisse_usd': enc_usd,
        'encaisse_cdf': enc_cdf,
        'impaye_usd': max(0.0, fact_usd - enc_usd),
        'impaye_cdf': max(0.0, fact_cdf - enc_cdf),
        'cdf_indisponible': int(totaux['cdf_indisponible'] or 0),
        'categories': categories,
    }


def _base_examens(user, famille):
    from .views import _filtrer_famille_examen, _filtrer_succursale_examens

    qs = ExamEffectuez.objects.select_related(
        'patient', 'examen', 'examen__type', 'consultation',
        'consultation__service_soin', 'valide_par')
    qs = _filtrer_succursale_examens(qs, user)
    return _filtrer_famille_examen(qs, famille)


def _libelle_categorie(valeur):
    return (valeur or '').strip() or 'Non renseignée'


def construire_contexte(user, famille, filtres):
    """Toutes les données du rapport, calculées sur les mêmes filtres."""
    base = _base_examens(user, famille)
    debut, fin = filtres['date_debut'], filtres['date_fin']
    base = _appliquer_categorie(base, filtres['categorie'])
    if filtres['origine']:
        base = base.filter(origine=filtres['origine'])

    demandes = base.filter(created_at__date__gte=debut,
                           created_at__date__lte=fin).distinct()
    # DATE EFFECTIVE : une ligne REALISE peut ne pas porter `date_validation`
    # (protocole/validation ancien ou import). Elle reste réalisée et doit
    # compter ; on retombe alors sur sa date de création, sans inventer.
    realisees = _annotate_prix(
        base.filter(statut='REALISE', resultatpatient__isnull=False)
        .annotate(_date_effective=Coalesce('date_validation', 'created_at'))
        .filter(_date_effective__date__gte=debut,
                _date_effective__date__lte=fin)
        .exclude(motif_non_realise=MOTIF_ANNULE).distinct())
    annules = (base.filter(motif_non_realise=MOTIF_ANNULE)
               .filter(Q(date_validation__date__gte=debut,
                         date_validation__date__lte=fin)
                       | Q(date_validation__isnull=True,
                           created_at__date__gte=debut,
                           created_at__date__lte=fin)).distinct())

    totaux_realises = realisees.aggregate(
        usd=Sum('_prix_usd'), cdf=Sum('_prix_cdf'),
        cdf_indisponible=Sum('_cdf_indisponible'))
    recettes_usd = totaux_realises['usd'] or 0
    recettes_cdf = totaux_realises['cdf'] or 0
    cdf_indisponible = int(totaux_realises['cdf_indisponible'] or 0)
    recettes = recettes_usd
    montant_demande = demandes.aggregate(
        total=Sum('prix_applique'))['total'] or 0

    # ── Par catégorie de patient ────────────────────────────────────────
    par_categorie = []
    for ligne in (demandes.values('patient__categorie_malade__designation',
                                  'patient__statut')
                  .annotate(n=Count('id', distinct=True),
                            montant=Sum('prix_applique'))
                  .order_by('-n')):
        par_categorie.append({
            'label': _libelle_categorie(
                ligne['patient__categorie_malade__designation']
                or ligne['patient__statut']),
            'demandes': ligne['n'] or 0,
            'montant': ligne['montant'] or 0,
        })
    realisees_categorie = []
    for ligne in (realisees.values('patient__categorie_malade__designation',
                                   'patient__statut')
                  .annotate(n=Count('id', distinct=True),
                            montant_usd=Sum('_prix_usd'),
                            montant_cdf=Sum('_prix_cdf'),
                            cdf_indisponible=Sum('_cdf_indisponible'))
                  .order_by('-n')):
        realisees_categorie.append({
            'label': _libelle_categorie(
                ligne['patient__categorie_malade__designation']
                or ligne['patient__statut']),
            'realises': ligne['n'] or 0,
            'montant': ligne['montant_usd'] or 0,
            'montant_usd': ligne['montant_usd'] or 0,
            'montant_cdf': ligne['montant_cdf'] or 0,
            'cdf_indisponible': int(ligne['cdf_indisponible'] or 0),
        })

    # ── Par origine ─────────────────────────────────────────────────────
    par_origine = []
    for ligne in (demandes.values('origine')
                  .annotate(n=Count('id', distinct=True),
                            montant=Sum('prix_applique')).order_by('origine')):
        par_origine.append({
            'label': dict(ORIGINES).get(ligne['origine'], ligne['origine']),
            'demandes': ligne['n'] or 0,
            'montant': ligne['montant'] or 0,
        })

    # ── Évolution par jour ──────────────────────────────────────────────
    jours_demandes = {
        ligne['jour']: ligne['n']
        for ligne in demandes.annotate(jour=TruncDate('created_at'))
        .values('jour').annotate(n=Count('id', distinct=True))
    }
    jours_realises = {
        ligne['jour']: ligne['n']
        for ligne in realisees.annotate(jour=TruncDate('_date_effective'))
        .values('jour').annotate(n=Count('id', distinct=True))
    }
    evolution = []
    for jour in sorted(set(jours_demandes) | set(jours_realises)):
        evolution.append({
            'date': jour.strftime('%d/%m/%Y') if jour else '—',
            'demandes': jours_demandes.get(jour, 0),
            'realises': jours_realises.get(jour, 0),
        })

    # ── Classement des examens ──────────────────────────────────────────
    top_examens = list(
        demandes.exclude(examen__isnull=True)
        .values('examen__examen')
        .annotate(n=Count('id', distinct=True),
                  montant=Sum('prix_applique'))
        .order_by('-n')[:15])

    # ── Consommables transférés au service ───────────────────────────────
    consommables = []
    consommation_qs = (ConsommationAccessoire.objects
                       .filter(statut='VALIDEE', annulee=False,
                               transfert__service__location=famille,
                               date__date__gte=debut,
                               date__date__lte=fin)
                       .select_related('article', 'patient', 'transfert'))
    consommation_qs = _filtre_societe(consommation_qs, user)
    for ligne in (consommation_qs.values('article__designation')
                  .annotate(qte=Sum('quantite_sortie'),
                            valeur=Sum(F('quantite_sortie')
                                       * F('article__prix_vente')))):
        consommables.append({
            'article': ligne['article__designation'] or '—',
            'qte': ligne['qte'] or 0,
            'valeur': ligne['valeur'] or 0,
        })

    # ── Produits rattachés au service et achats qui lui sont imputés ─────
    produits = list(
        _filtre_societe(Farticle.objects.filter(LOCATION_id=famille), user)
        .order_by('designation')
        .values('article', 'designation', 'prix_achat', 'prix_vente'))
    achats_qs = _filtre_societe(
        Fmvts.objects.filter(location_id=famille, ajustement_id='ACH',
                             ndatemvt__gte=int(debut.strftime('%Y%m%d')),
                             ndatemvt__lte=int(fin.strftime('%Y%m%d'))),
        user)
    achats = achats_qs.aggregate(
        n=Count('mvt', distinct=True),
        montant=Sum(F('qte_entree') * F('prix_achat')))
    achats = {'n': achats['n'] or 0,
              'montant': round(float(achats['montant'] or 0), 2)}

    # UNION des catégories : une catégorie qui a des examens RÉALISÉS dans la
    # période doit apparaître même si aucune demande n'y a été créée pendant
    # ces mêmes dates (demande antérieure, résultat validé maintenant).
    categories_combinees = []
    index = {}
    for ligne in par_categorie:
        cle = ligne['label']
        index[cle] = {
            'label': cle, 'demandes': ligne['demandes'],
            'realises': 0, 'montant_demande': ligne['montant'],
            'montant_realise': 0, 'cdf_indisponible': 0,
        }
        categories_combinees.append(index[cle])
    for ligne in realisees_categorie:
        cle = ligne['label']
        if cle not in index:
            index[cle] = {
                'label': cle, 'demandes': 0, 'realises': 0,
                'montant_demande': 0, 'montant_realise': 0,
                'cdf_indisponible': 0,
            }
            categories_combinees.append(index[cle])
        index[cle]['realises'] = ligne['realises']
        index[cle]['montant_realise'] = ligne['montant_usd']
        index[cle]['montant_realise_usd'] = ligne['montant_usd']
        index[cle]['montant_realise_cdf'] = ligne['montant_cdf']
        index[cle]['cdf_indisponible'] = ligne['cdf_indisponible']

    return {
        'famille': famille,
        'titre': FAMILLES[famille]['titre'],
        'sous_titre': FAMILLES[famille]['sous_titre'],
        'filtres': filtres,
        'categories': list(_options_categories(user)),
        'origines': ORIGINES,
        'demandes': demandes.count(),
        'realises': realisees.count(),
        'annules': annules.count(),
        'recettes': round(float(recettes_usd or 0), 2),
        'recettes_usd': round(float(recettes_usd or 0), 2),
        'recettes_cdf': round(float(recettes_cdf or 0), 2),
        'cdf_indisponible': cdf_indisponible,
        'montant_demande': round(float(montant_demande or 0), 2),
        'par_categorie': par_categorie,
        'realises_par_categorie': realisees_categorie,
        'categories_combinees': categories_combinees,
        'par_origine': par_origine,
        'evolution': evolution,
        'top_examens': top_examens,
        'consommables': consommables,
        'produits': produits,
        'achats': achats,
        'periode_libelle': '%s au %s' % (
            debut.strftime('%d/%m/%Y'), fin.strftime('%d/%m/%Y')),
    }


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------

def _p(texte, style):
    from xml.sax.saxutils import escape
    from reportlab.platypus import Paragraph
    return Paragraph(escape('' if texte is None else str(texte)), style)


def _tableau(entetes, lignes, largeur, ratios, styles):
    from reportlab.lib import colors
    from reportlab.platypus import Table, TableStyle

    donnees = [[_p(h, styles['petit_b']) for h in entetes]]
    donnees += lignes
    table = Table(donnees, colWidths=[largeur * r for r in ratios],
                  repeatRows=1)
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#DDE3EA')),
        ('GRID', (0, 0), (-1, -1), 0.35, colors.HexColor('#9AA5B1')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ('LEFTPADDING', (0, 0), (-1, -1), 3),
        ('RIGHTPADDING', (0, 0), (-1, -1), 3),
    ]))
    return table


def generer_pdf(contexte, request):
    from io import BytesIO
    from django.utils import timezone
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer)

    base = styles_de_base()
    titre = ParagraphStyle('SvcTitre', parent=base['TitreDocument'],
                           fontSize=14, leading=17, alignment=TA_CENTER)
    meta = ParagraphStyle('SvcMeta', parent=base['Normal'],
                          fontName='Helvetica', fontSize=8, leading=11)
    section = ParagraphStyle('SvcSection', parent=base['SousTitre'],
                             fontSize=10, leading=13)
    petit = ParagraphStyle('SvcPetit', parent=base['Normal'],
                           fontName='Helvetica', fontSize=8, leading=10)
    petit_b = ParagraphStyle('SvcPetitB', parent=petit,
                             fontName='Helvetica-Bold')
    styles = {'petit': petit, 'petit_b': petit_b}

    # Les tableaux de ce rapport ont au plus 4 colonnes : PORTRAIT.
    pagesize = A4
    largeur = pagesize[0] - 2.4 * cm
    succursale = getattr(request.user, 'surcu', None)
    logo = logo_de(succursale)
    filtres = contexte['filtres']
    categorie = next((c['designation'] for c in contexte['categories']
                      if str(c['id']) == str(filtres['categorie'])), '')
    if filtres['categorie'] == 'none':
        categorie = 'Non renseignée'
    origine = dict(ORIGINES).get(filtres['origine'], 'Toutes')

    story = [
        Paragraph(contexte['titre'].upper(), titre),
        Spacer(1, 6),
        Paragraph('Établissement : <b>%s</b> — Période : <b>%s</b>' % (
            str(getattr(succursale, 'designation', '') or '—'),
            contexte['periode_libelle']), meta),
        Paragraph('Origine : <b>%s</b> — Catégorie de patient : <b>%s</b>' % (
            origine, categorie or 'Toutes'), meta),
        Paragraph('Généré le %s par <b>%s</b>' % (
            timezone.localtime().strftime('%d/%m/%Y à %H:%M'),
            request.user.get_full_name() or request.user.username), meta),
        Spacer(1, 8),
        Paragraph('SYNTHÈSE', section),
    ]

    cdf_synthese = '%.2f' % contexte['recettes_cdf']
    if contexte.get('cdf_indisponible'):
        cdf_synthese += ' (%s sans taux historique)' % contexte['cdf_indisponible']
    synthese = [
        [_p('Examens demandés', petit), _p(contexte['demandes'], petit_b),
         _p('Examens réalisés', petit), _p(contexte['realises'], petit_b)],
        [_p('Montant demandé (USD)', petit),
         _p('%.2f' % contexte['montant_demande'], petit_b),
         _p('Recettes réalisées (USD)', petit),
         _p('%.2f' % contexte['recettes_usd'], petit_b)],
        [_p('Recettes réalisées (CDF)', petit),
         _p(cdf_synthese, petit_b),
         _p('Examens annulés', petit), _p(contexte['annules'], petit_b)],
    ]
    story.append(_tableau(['Indicateur', 'Valeur', 'Indicateur', 'Valeur'],
                          synthese, largeur,
                          [0.32, 0.18, 0.32, 0.18], styles))
    story.append(Spacer(1, 8))

    if contexte['par_origine']:
        story.append(Paragraph('PAR ORIGINE', section))
        lignes = [[_p(l['label'], petit), _p(l['demandes'], petit_b),
                   _p('%.2f' % float(l['montant'] or 0), petit_b)]
                  for l in contexte['par_origine']]
        story.append(_tableau(['Origine', 'Demandes', 'Montant USD'],
                              lignes, largeur, [0.5, 0.25, 0.25], styles))
        story.append(Spacer(1, 8))

    story.append(Paragraph('PAR CATÉGORIE DE PATIENT', section))
    lignes = []
    for l in contexte['categories_combinees']:
        lignes.append([
            _p(l['label'], petit), _p(l['demandes'], petit_b),
            _p(l['realises'], petit_b),
            _p('%.2f' % float(l.get('montant_realise_usd') or 0), petit_b),
            _p('%.2f%s' % (
                float(l.get('montant_realise_cdf') or 0),
                (' (%s sans taux)' % l.get('cdf_indisponible')
                 if l.get('cdf_indisponible') else '')), petit_b),
        ])
    if not lignes:
        lignes = [[_p('Aucune donnée pour ces filtres.', petit)] +
                  [_p('', petit)] * 4]
    story.append(_tableau(['Catégorie', 'Demandés', 'Réalisés',
                           'Recette USD', 'Recette CDF'], lignes, largeur,
                          [0.32, 0.12, 0.12, 0.22, 0.22], styles))
    story.append(Spacer(1, 8))

    if contexte['famille'] == 'LABORATOIRE' and contexte['evolution']:
        story.append(Paragraph('ÉVOLUTION PAR JOUR', section))
        lignes = [[_p(l['date'], petit), _p(l['demandes'], petit_b),
                   _p(l['realises'], petit_b)]
                  for l in contexte['evolution']]
        story.append(_tableau(['Date', 'Demandés', 'Réalisés'], lignes,
                              largeur, [0.6, 0.2, 0.2], styles))
        story.append(Spacer(1, 8))

    if contexte['top_examens']:
        story.append(Paragraph('EXAMENS LES PLUS DEMANDÉS', section))
        lignes = [[_p(l['examen__examen'] or '—', petit),
                   _p(l['n'], petit_b),
                   _p('%.2f' % float(l['montant'] or 0), petit_b)]
                  for l in contexte['top_examens']]
        story.append(_tableau(['Examen', 'Demandes', 'Montant USD'], lignes,
                              largeur, [0.6, 0.18, 0.22], styles))
        story.append(Spacer(1, 8))

    if contexte['famille'] == 'LABORATOIRE':
        story.append(Paragraph('CONSOMMABLES TRANSFÉRÉS AU SERVICE', section))
        lignes = [[_p(l['article'], petit), _p(l['qte'], petit_b),
                   _p('%.2f' % float(l['valeur'] or 0), petit_b)]
                  for l in contexte['consommables']]
        if not lignes:
            lignes = [[_p('Aucune consommation validée sur cette période.', petit)] +
                      [_p('', petit)] * 2]
        story.append(_tableau(['Produit', 'Quantité sortie', 'Valeur USD'],
                              lignes, largeur, [0.55, 0.2, 0.25], styles))
        story.append(Spacer(1, 8))

        story.append(Paragraph('ACHATS IMPUTÉS AU SERVICE', section))
        story.append(Paragraph(
            'Mouvements d’achat enregistrés sur le service : <b>%s</b> — '
            'montant : <b>%.2f USD</b>.' % (
                contexte['achats']['n'], contexte['achats']['montant']), petit))
        story.append(Spacer(1, 8))

        story.append(Paragraph('PRODUITS RATTACHÉS AU SERVICE', section))
        lignes = [[_p(p['designation'] or '—', petit),
                   _p('%.2f' % float(p['prix_vente'] or 0), petit_b)]
                  for p in contexte['produits']]
        if not lignes:
            lignes = [[_p('Aucun produit rattaché à ce service.', petit)] +
                      [_p('', petit)]]
        story.append(_tableau(['Produit', 'Prix de vente USD'], lignes,
                              largeur, [0.75, 0.25], styles))

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=pagesize,
        leftMargin=1.2 * cm, rightMargin=1.2 * cm,
        topMargin=marge_haute(), bottomMargin=3.4 * cm,
        pageCompression=0, title=contexte['titre'],
        author=request.user.get_full_name() or request.user.username,
    )

    def entete_pied(canvas, document):
        dessiner_entete_et_pied(
            canvas, document, succursale, logo=logo,
            mention=contexte['titre'])

    doc.build(story, onFirstPage=entete_pied, onLaterPages=entete_pied)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Vues
# ---------------------------------------------------------------------------

def _refus_service(request, famille):
    from stock.contexts import session_active

    if request.user.is_superuser:
        return None
    poste = session_active(request)
    autorises = {'LABORATOIRE': ('LABORATOIRE',),
                 'IMAGERIE': ('AFFECTATION_IMAGERIE', 'IMAGERIE')}[famille]
    if poste in autorises:
        return None
    # Le médecin superviseur garde la lecture et l'impression du tableau de
    # bord de suivi, jamais les écrans opérationnels.
    medecin = getattr(request.user, 'medecin', None)
    if medecin is None:
        try:
            from .models import Medecin
            medecin = Medecin.objects.filter(user_id=request.user.id).first()
        except Exception:
            medecin = None
    if medecin is not None and medecin.superviseur:
        return None
    return ("Ce rapport est réservé au service %s." % famille)


def _page(request, famille):
    refus = _refus_service(request, famille)
    if refus:
        from django.contrib import messages
        messages.error(request, refus)
        from django.shortcuts import redirect
        return redirect('gestionstock:home')
    filtres = _filtres(request)
    contexte = construire_contexte(request.user, famille, filtres)
    contexte['url_pdf'] = FAMILLES[famille]['url_pdf']
    return render(request, 'CentreMedical/rapport_service.html', contexte)


def _pdf(request, famille):
    refus = _refus_service(request, famille)
    if refus:
        return HttpResponse(refus, status=403,
                            content_type='text/plain; charset=utf-8')
    filtres = _filtres(request)
    contexte = construire_contexte(request.user, famille, filtres)
    pdf = generer_pdf(contexte, request)
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = (
        'inline; filename="rapport_%s.pdf"' % famille.lower())
    return response


@login_required
def rapport_service_labo(request):
    return _page(request, 'LABORATOIRE')


@login_required
def rapport_service_labo_pdf(request):
    return _pdf(request, 'LABORATOIRE')


@login_required
def rapport_service_imagerie(request):
    return _page(request, 'IMAGERIE')


@login_required
def rapport_service_imagerie_pdf(request):
    return _pdf(request, 'IMAGERIE')
