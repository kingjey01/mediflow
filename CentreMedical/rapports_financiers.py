# -*- coding: utf-8 -*-
"""Rapports financiers centralisés Mediflow — écran, PDF, Excel."""
from datetime import date, datetime, timedelta
from django.db.models import Count, Q, Sum
from django.utils import timezone
from django.http import HttpResponse
from gestionstock.models import Societe
from parametrage.models import succursales_accessibles
from .models import (Caisse, Consultation, CorrectionFacture, Facture,
                     LigneFacture, Paiement, Patient, Passage,
                     PrestationFacturable, PriseEnCharge, ServiceSoin)

RAPPORTS = [
    ('journalier', 'Journalier de caisse', "Clôture et contrôle des encaissements", 'fa-wallet'),
    ('creances', 'Créances et impayés', "Soldes et ancienneté des dettes", 'fa-receipt'),
    ('ca_service', "Chiffre d'affaires par service", 'Facturation et encaissements', 'fa-chart-bar'),
    ('tresorerie', 'Trésorerie', 'Entrées, sorties et soldes', 'fa-landmark'),
    ('partenaires', 'Assurances et partenaires', 'Relevés et recouvrement', 'fa-building'),
    ('controle', 'Contrôle des opérations', 'Remises, annulations et remboursements', 'fa-clipboard-list'),
    ('non_facturees', 'Prestations non facturées', 'Détection des omissions', 'fa-tasks'),
    ('comparatif', 'Comparatif mensuel', 'Évolution des résultats financiers', 'fa-calendar-alt'),
]
CODES = {c[0]: c for c in RAPPORTS}


def _scope(qs, user, champ='sirccussal'):
    if getattr(user, 'is_superuser', False) or not getattr(user, 'surcu_id', None):
        return qs
    return qs.filter(Q(**{champ + '__in': succursales_accessibles(user)})
                     | Q(**{champ + '__isnull': True}))


def _scope_factures(user):
    return _scope(Facture.objects.all(), user)


def _periode(params):
    today = timezone.localdate()
    code = (params.get('periode') or 'mois').strip()
    debut, fin = today.replace(day=1), today
    libelle = 'Mois en cours'
    if code == 'aujourdhui':
        debut = fin = today; libelle = "Aujourd'hui"
    elif code == 'hier':
        debut = fin = today - timedelta(days=1); libelle = 'Hier'
    elif code == 'semaine':
        debut = today - timedelta(days=today.weekday()); fin = today; libelle = 'Semaine en cours'
    elif code == 'annee':
        debut = today.replace(month=1, day=1); fin = today; libelle = 'Année en cours'
    elif code == 'personnalise':
        try: debut = datetime.strptime(params.get('date_debut') or '', '%Y-%m-%d').date()
        except ValueError: debut = today.replace(day=1)
        try: fin = datetime.strptime(params.get('date_fin') or '', '%Y-%m-%d').date()
        except ValueError: fin = today
        if debut > fin: debut, fin = fin, debut
        libelle = 'Période personnalisée'
    return debut, fin, libelle, code


def _intervalles(qs, champ, debut, fin):
    # DateField (Caisse.date_op) vs DateTimeField (created_at, date_confirmation…).
    try:
        champ_obj = qs.model._meta.get_field(champ.replace('__', '.'))
    except Exception:
        champ_obj = None
    if champ_obj is not None and champ_obj.get_internal_type() == 'DateField':
        return qs.filter(**{champ + '__gte': debut, champ + '__lte': fin})
    return qs.filter(**{champ + '__date__gte': debut, champ + '__date__lte': fin})


def _fmt(v): return '%.2f' % float(v or 0)


def _nom(u):
    if not u: return '—'
    return ((u.get_full_name() or '').strip() or getattr(u, 'username', '') or '—')


def construire_rapport(user, code, params):
    if code not in CODES: raise ValueError('Rapport inconnu.')
    debut, fin, libelle, periode_code = _periode(params)
    base_f = _scope_factures(user)
    service_id = (params.get('service') or '').strip()
    mode = (params.get('mode') or '').strip()
    devise = (params.get('devise') or '').strip()
    patient_id = (params.get('patient') or '').strip()
    partenaire = (params.get('partenaire') or '').strip()
    titre, sous_titre, _ = CODES[code][1], CODES[code][2], CODES[code][3]
    cards, rows, note = [], [], ''
    if code == 'journalier':
        qs = _scope(Paiement.objects.filter(facture__in=base_f), user, 'facture__sirccussal')
        qs = _intervalles(qs, 'date_confirmation', debut, fin).filter(statut='CONFIRME')
        if mode: qs = qs.filter(mode=mode)
        if patient_id.isdigit(): qs = qs.filter(facture__patient_id=int(patient_id))
        qs = qs.select_related('facture', 'facture__patient', 'caissier', 'caisse', 'confirme_par')
        tot_usd = sum(float(p.montant_usd or 0) for p in qs); tot_cdf = sum(float(p.montant_cdf or 0) for p in qs)
        cards = [('Encaissements confirmés', qs.count()), ('Total USD', _fmt(tot_usd)), ('Total CDF', _fmt(tot_cdf))]
        par_mode = {}
        for p in qs:
            d = par_mode.setdefault(p.get_mode_display(), {'n': 0, 'usd': 0.0, 'cdf': 0.0})
            d['n'] += 1; d['usd'] += float(p.montant_usd or 0); d['cdf'] += float(p.montant_cdf or 0)
        columns = ['Date', 'Facture', 'Patient', 'Mode', 'Caissier', 'Montant USD', 'Montant CDF']
        for p in qs.order_by('-date_confirmation', '-id'):
            rows.append([p.date_confirmation.strftime('%d/%m/%Y %H:%M') if p.date_confirmation else '—',
                         p.facture.reference if p.facture else '—',
                         p.facture.patient.nom if p.facture and p.facture.patient else '—',
                         p.get_mode_display(), _nom(p.caissier or p.confirme_par),
                         _fmt(p.montant_usd), _fmt(p.montant_cdf)])
        note = 'Espèces et paiements électroniques (mobile money, banque) sont distingués par mode. Aucun solde d’ouverture ni écart de comptage n’est enregistré dans Mediflow.'
    elif code == 'creances':
        qs = base_f.exclude(statut__in=('ANNULEE', 'PAYEE')).filter(reste_usd__gt=0.001)
        qs = _intervalles(qs, 'created_at', debut, fin)
        if service_id.isdigit(): qs = qs.filter(service_id=int(service_id))
        if patient_id.isdigit(): qs = qs.filter(patient_id=int(patient_id))
        if partenaire: qs = qs.filter(prises_en_charge__tiers__icontains=partenaire).distinct()
        qs = qs.select_related('patient', 'passage', 'consultation', 'service').order_by('created_at')
        total = sum(float(f.reste_usd or 0) for f in qs); total_cdf = sum(float(f.reste_cdf or 0) for f in qs)
        buckets = {'0-30 j': 0.0, '31-60 j': 0.0, '61-90 j': 0.0, '> 90 j': 0.0}
        now = timezone.localdate()
        for f in qs:
            age = (now - (f.created_at.date() if getattr(f, 'created_at', None) else now)).days
            key = '0-30 j' if age <= 30 else ('31-60 j' if age <= 60 else ('61-90 j' if age <= 90 else '> 90 j'))
            buckets[key] += float(f.reste_usd or 0)
        cards = [('Factures avec solde', qs.count()), ('Reste USD', _fmt(total)), ('Reste CDF', _fmt(total_cdf))] + [(k, _fmt(v)) for k, v in buckets.items()]
        columns = ['Patient', 'Facture', 'Consultation', 'Date facture', 'Total USD', 'Payé USD', 'Reste USD', 'Reste CDF', 'Ancienneté (jours)', 'Statut']
        for f in qs:
            age = (now - f.created_at.date()).days if f.created_at else 0
            rows.append([f.patient.nom if f.patient else '—', f.reference or f.id,
                         f.consultation_id or getattr(f.passage, 'consultation_id', '') or '—',
                         f.created_at.strftime('%d/%m/%Y') if f.created_at else '—',
                         _fmt(f.total_usd), _fmt(getattr(f, 'paye_usd', 0)), _fmt(f.reste_usd),
                         _fmt(f.reste_cdf), age, f.get_statut_display()])
        note = 'Ancienneté calculée depuis la date de création de la facture ; aucune échéance contractuelle n’est enregistrée dans Mediflow.'
    elif code == 'ca_service':
        qs = _intervalles(base_f.exclude(statut='ANNULEE'), 'created_at', debut, fin)
        if service_id.isdigit(): qs = qs.filter(service_id=int(service_id))
        if patient_id.isdigit(): qs = qs.filter(patient_id=int(patient_id))
        qs = qs.prefetch_related('lignes', 'paiements').select_related('service')
        agg = {}
        for f in qs:
            svc = f.service.designation if f.service else 'Non ventilé'
            d = agg.setdefault(svc, {'n': 0, 'brut_usd': 0.0, 'brut_cdf': 0.0, 'net_usd': 0.0,
                                     'net_cdf': 0.0, 'remises': 0.0, 'paye_usd': 0.0, 'reste_usd': 0.0})
            d['n'] += 1
            brut_u = sum(float(l.montant_usd or 0) for l in f.lignes.all())
            brut_c = sum(float(l.montant_cdf or 0) for l in f.lignes.all())
            d['brut_usd'] += brut_u; d['brut_cdf'] += brut_c
            d['net_usd'] += float(f.total_usd or 0); d['net_cdf'] += float(f.total_cdf or 0)
            d['remises'] += max(0.0, brut_u - float(f.total_usd or 0))
            d['paye_usd'] += sum(float(p.montant_usd or 0) for p in f.paiements.all() if p.statut == 'CONFIRME')
            d['reste_usd'] += float(f.reste_usd or 0)
        cards = [('Services', len(agg)), ('Net facturé USD', _fmt(sum(v['net_usd'] for v in agg.values()))),
                 ('Encaissé USD', _fmt(sum(v['paye_usd'] for v in agg.values()))),
                 ('Reste USD', _fmt(sum(v['reste_usd'] for v in agg.values())))]
        columns = ['Service', 'Factures', 'Brut USD', 'Remises / ajust.', 'Net USD', 'Net CDF', 'Encaissé USD', 'Reste USD']
        for svc, v in sorted(agg.items()):
            rows.append([svc, v['n'], _fmt(v['brut_usd']), _fmt(v['remises']), _fmt(v['net_usd']),
                         _fmt(v['net_cdf']), _fmt(v['paye_usd']), _fmt(v['reste_usd'])])
        note = 'Un encaissement est rattaché à la facture ; lorsqu’une facture couvre plusieurs services, la ventilation par service n’est pas disponible et les montants restent non ventilés.'
    elif code == 'tresorerie':
        qs = _scope(Caisse.objects.all(), user)
        qs = _intervalles(qs, 'date_op', debut, fin).select_related('patient', 'user')
        if mode == 'ESPECES': qs = qs.filter(type_operation='ENTREE')
        tot_ent_usd = sum(float(c.montant_dollars or 0) for c in qs if c.type_operation == 'ENTREE')
        tot_ent_cdf = sum(float(c.montant_francs or 0) for c in qs if c.type_operation == 'ENTREE')
        tot_sor_usd = sum(float(c.montant_dollars or 0) for c in qs if c.type_operation != 'ENTREE')
        tot_sor_cdf = sum(float(c.montant_francs or 0) for c in qs if c.type_operation != 'ENTREE')
        cards = [('Entrées USD', _fmt(tot_ent_usd)), ('Entrées CDF', _fmt(tot_ent_cdf)),
                 ('Sorties USD', _fmt(tot_sor_usd)), ('Sorties CDF', _fmt(tot_sor_cdf)),
                 ('Flux net USD', _fmt(tot_ent_usd - tot_sor_usd))]
        columns = ['Date', 'Type', 'Libellé', 'Patient', 'Agent', 'Montant USD', 'Montant CDF']
        for c in qs.order_by('-date_op', '-id'):
            rows.append([c.date_op.strftime('%d/%m/%Y') if c.date_op else '—', c.get_type_operation_display(),
                         c.libelle_consultation or '—', c.patient.nom if c.patient else '—',
                         _nom(c.user), _fmt(c.montant_dollars), _fmt(c.montant_francs)])
        note = 'Flux financiers enregistrés uniquement : les soldes d’ouverture, comptes bancaires et dépenses complètes ne sont pas gérés dans Mediflow.'
    elif code == 'partenaires':
        qs = _scope(PriseEnCharge.objects.all(), user).filter(actif=True)
        qs = _intervalles(qs, 'created_at', debut, fin)
        if partenaire: qs = qs.filter(tiers__icontains=partenaire)
        qs = qs.select_related('facture', 'facture__patient', 'patient',
                               'patient__categorie_malade',
                               'facture__patient__categorie_malade')
        agg = {}
        for p in qs:
            patient = p.patient or (p.facture.patient if p.facture else None)
            cat = getattr(getattr(patient, 'categorie_malade', None), 'designation', None)
            # Les catégories réelles de patients (IMTEX, IMF, OI, …) sont la
            # source du regroupement partenaire ; le libellé du tiers payeur
            # complète seulement les dossiers sans catégorie.
            libelle = cat or p.tiers or '—'
            d = agg.setdefault(libelle, {'factures': set(), 'patients': set(), 'usd': 0.0, 'cdf': 0.0, 'reste': 0.0})
            if p.facture_id: d['factures'].add(p.facture_id)
            if (p.patient_id or (p.facture.patient_id if p.facture else None)):
                d['patients'].add(p.patient_id or p.facture.patient_id)
            d['usd'] += float(p.montant_couvert_usd or 0); d['cdf'] += float(p.montant_couvert_cdf or 0)
            if p.facture_id: d['reste'] += float(p.facture.reste_usd or 0)
        cards = [('Partenaires', len(agg)), ('Couvert USD', _fmt(sum(v['usd'] for v in agg.values()))),
                 ('Reste patients USD', _fmt(sum(v['reste'] for v in agg.values())))]
        columns = ['Partenaire', 'Patients', 'Factures', 'Montant couvert USD', 'Montant couvert CDF', 'Reste facture USD']
        for tiers, v in sorted(agg.items(), key=lambda x: -x[1]['usd']):
            rows.append([tiers, len(v['patients']), len(v['factures']), _fmt(v['usd']), _fmt(v['cdf']), _fmt(v['reste'])])
        note = 'Regroupement par tiers payeur enregistré dans les prises en charge ; aucune donnée médicale nominative n’est exportée.'
    elif code == 'controle':
        rows_all = []
        qs_corr = _intervalles(_scope(CorrectionFacture.objects.all(), user), 'created_at', debut, fin).select_related('facture', 'auteur')
        for c in qs_corr:
            rows_all.append([c.created_at.strftime('%d/%m/%Y %H:%M') if c.created_at else '—', 'Correction facture',
                             c.facture.reference if c.facture else '—', _nom(c.auteur), c.motif or '—',
                             str(c.ancienne_valeur.get('total_usd', '—')) if isinstance(c.ancienne_valeur, dict) else '—',
                             str(c.nouvelle_valeur.get('total_usd', '—')) if isinstance(c.nouvelle_valeur, dict) else '—'])
        qs_ann = _intervalles(base_f.filter(statut='ANNULEE'), 'updated_at', debut, fin).select_related('patient', 'user')
        for f in qs_ann:
            rows_all.append([f.updated_at.strftime('%d/%m/%Y %H:%M') if f.updated_at else '—', 'Annulation facture',
                             f.reference or f.id, _nom(f.user), f.observation or '—', _fmt(f.total_usd), '0.00'])
        qs_pa = _intervalles(_scope(Paiement.objects.all(), user, 'facture__sirccussal'), 'date_paiement', debut, fin).filter(statut__in=('EN_ATTENTE', 'ANNULE')).select_related('facture', 'caissier')
        for p in qs_pa:
            rows_all.append([p.date_paiement.strftime('%d/%m/%Y %H:%M') if p.date_paiement else '—',
                             'Paiement ' + p.get_statut_display(), p.facture.reference if p.facture else '—',
                             _nom(p.caissier), p.observation or '—', _fmt(p.montant_usd), '—'])
        qs_rem = _intervalles(base_f, 'created_at', debut, fin).prefetch_related('lignes')
        for f in qs_rem:
            for l in f.lignes.all():
                if l.gratuite or l.incluse or l.type_regle == 'GRATUITE':
                    rows_all.append([f.created_at.strftime('%d/%m/%Y %H:%M') if f.created_at else '—',
                                     'Remise / ligne gratuite', f.reference or f.id, _nom(f.user),
                                     l.designation, _fmt(l.prix_unitaire_usd), '0.00'])
        rows = sorted(rows_all, key=lambda r: r[0], reverse=True)
        cards = [('Opérations', len(rows)),
                 ('Corrections', len(qs_corr)), ('Annulations facture', qs_ann.count()),
                 ('Paiements en attente/annulés', qs_pa.count())]
        columns = ['Date', 'Type opération', 'Référence', 'Utilisateur', 'Motif', 'Montant initial USD', 'Montant final USD']
        note = 'Les remises, annulations, corrections et paiements non confirmés sont distingués. Les informations absentes de l’historique sont indiquées « — ».'
    elif code == 'non_facturees':
        qs = _scope(PrestationFacturable.objects.all(), user)
        qs = _intervalles(qs, 'date_prestation', debut, fin).filter(
            Q(facture__isnull=True) | Q(facture__statut='ANNULEE')).exclude(statut__in=('ANNULEE', 'PAYEE'))
        if service_id.isdigit(): qs = qs.filter(Q(service_origine_id=int(service_id)) | Q(service_destination_id=int(service_id)))
        if patient_id.isdigit(): qs = qs.filter(patient_id=int(patient_id))
        qs = qs.select_related('patient', 'consultation', 'passage', 'service_origine', 'service_destination')
        total_usd = sum(float(p.montant_usd or 0) for p in qs if p.montant_usd)
        total_cdf = sum(float(p.montant_cdf or 0) for p in qs if p.montant_cdf)
        cards = [('Prestations non facturées', qs.count()), ('Montant estimatif USD', _fmt(total_usd)),
                 ('Montant estimatif CDF', _fmt(total_cdf))]
        columns = ['Date', 'Patient', 'Consultation', 'Venue', 'Service', 'Type', 'Prestation', 'Qté', 'Tarif USD', 'Montant estimatif USD', 'Statut source']
        for p in qs.order_by('-date_prestation'):
            svc = p.service_destination or p.service_origine
            rows.append([p.date_prestation.strftime('%d/%m/%Y %H:%M') if p.date_prestation else '—',
                         p.patient.nom if p.patient else '—', p.consultation_id or '—',
                         getattr(p.passage, 'numero_venue', '') or p.passage_id or '—',
                         svc.designation if svc else '—', p.get_source_type_display(), p.designation,
                         p.quantite, _fmt(p.prix_unitaire_usd), _fmt(p.montant_usd), p.get_statut_display()])
        note = 'Rapport de contrôle uniquement : aucune facture n’est créée. Les prestations gratuites, annulées, déjà facturées ou incluses dans un forfait sont exclues.'
    elif code == 'comparatif':
        today = timezone.localdate()
        mois = []
        y, m = today.year, today.month
        for _ in range(4):
            mois.append(date(y, m, 1))
            if m == 1: y, m = y - 1, 12
            else: m -= 1
        mois = list(reversed(mois))
        rows = []
        prev_usd = None
        for start in mois:
            end = (date(start.year + (1 if start.month == 12 else 0), 1 if start.month == 12 else start.month + 1, 1) - timedelta(days=1))
            fact = base_f.exclude(statut='ANNULEE').filter(created_at__date__gte=start, created_at__date__lte=end)
            net_usd = sum(float(f.total_usd or 0) for f in fact)
            pay = _scope(Paiement.objects.filter(facture__in=base_f, statut='CONFIRME'),
                         user, 'facture__sirccussal').filter(date_confirmation__date__gte=start, date_confirmation__date__lte=end)
            enc_usd = sum(float(p.montant_usd or 0) for p in pay)
            creances = 0.0
            for f in base_f.exclude(statut='ANNULEE').filter(created_at__date__lte=end):
                paye = sum(float(p.montant_usd or 0) for p in f.paiements.all() if p.statut == 'CONFIRME' and p.date_confirmation and p.date_confirmation.date() <= end)
                creances += max(0.0, float(f.total_usd or 0) - paye)
            var = None if prev_usd is None or abs(prev_usd) < 0.001 else round((net_usd - prev_usd) * 100.0 / prev_usd, 1)
            if prev_usd is not None and abs(prev_usd) < 0.001:
                var = None
            rows.append([start.strftime('%m/%Y'), len(fact), _fmt(net_usd), _fmt(enc_usd), _fmt(creances), '—' if var is None else '%s %%' % var])
            prev_usd = net_usd
        columns = ['Mois', 'Factures', 'Net facturé USD', 'Encaissé USD', 'Créances arrêtées fin de mois USD', 'Variation net %']
        cards = [('Mois comparés', len(rows))]
        note = 'Créances reconstituées à la fin de chaque mois à partir des factures émises et des paiements confirmés à cette date. Une variation sur base nulle est affichée « — ».'
    else:
        raise ValueError('Rapport inconnu.')
    return {
        'code': code, 'titre': titre, 'sous_titre': sous_titre,
        'debut': debut, 'fin': fin, 'periode_libelle': libelle,
        'cards': cards, 'columns': columns, 'rows': rows, 'note': note,
        'filtres': {'service': service_id, 'mode': mode, 'devise': devise,
                    'patient': patient_id, 'partenaire': partenaire,
                    'periode': periode_code},
    }


def _pdf(contexte, request):
    from io import BytesIO
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from django.utils.html import escape
    from .rapport_theme import dessiner_entete_et_pied, marge_haute, styles_de_base
    from .report_logo import logo_de
    buf = BytesIO()
    base = styles_de_base()
    title = ParagraphStyle('RF', parent=base['TitreDocument'], fontSize=13, leading=16, alignment=1)
    meta = ParagraphStyle('RM', parent=base['Normal'], fontName='Helvetica', fontSize=8, leading=11)
    petit = ParagraphStyle('RP', parent=base['Normal'], fontName='Helvetica', fontSize=7, leading=9)
    petit_b = ParagraphStyle('RPB', parent=petit, fontName='Helvetica-Bold')
    landscape_mode = len(contexte['columns']) >= 7
    pagesize = landscape(A4) if landscape_mode else A4
    largeur = pagesize[0] - 2.2 * cm
    succ = getattr(request.user, 'surcu', None)
    story = [Paragraph(escape(contexte['titre'].upper()), title), Spacer(1, 4),
             Paragraph('Période : <b>%s</b> — du %s au %s' % (escape(contexte['periode_libelle']),
                       contexte['debut'].strftime('%d/%m/%Y'), contexte['fin'].strftime('%d/%m/%Y')), meta),
             Spacer(1, 6)]
    if contexte['cards']:
        t = Table([[Paragraph(escape(str(k)), petit_b), Paragraph(escape(str(v)), petit)] for k, v in contexte['cards']],
                  colWidths=[largeur * .55, largeur * .45])
        t.setStyle([('GRID', (0, 0), (-1, -1), .3, colors.HexColor('#9AA5B1')),
                    ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#F2F4FA'))])
        story += [t, Spacer(1, 8)]
    head = [Paragraph(escape(c), petit_b) for c in contexte['columns']]
    table_rows = [head]
    for row in contexte['rows']:
        table_rows.append([Paragraph(escape(str(v if v is not None else '—')), petit) for v in row])
    if not contexte['rows']:
        table_rows.append([Paragraph('Aucune donnée pour cette période.', petit)] + [''] * (len(contexte['columns']) - 1))
    weights = [1.4, 1.3, 1.4, 1.3, 1.1, 1.1, 1.1, 1.1, 1.1, 1.1, 1.1][:len(contexte['columns'])]
    total_w = sum(weights) or 1
    t = Table(table_rows, colWidths=[largeur * w / total_w for w in weights], repeatRows=1)
    t.setStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#DDE3EA')),
                ('GRID', (0, 0), (-1, -1), .3, colors.HexColor('#9AA5B1')),
                ('VALIGN', (0, 0), (-1, -1), 'TOP')])
    story.append(t)
    if contexte.get('note'):
        story += [Spacer(1, 8), Paragraph(escape(contexte['note']), meta)]
    doc = SimpleDocTemplate(buf, pagesize=pagesize, leftMargin=1.1 * cm, rightMargin=1.1 * cm,
                            topMargin=marge_haute(), bottomMargin=3.4 * cm, title=contexte['titre'])
    def entete(canvas, document):
        dessiner_entete_et_pied(canvas, document, succ, logo=logo_de(succ),
                                mention='Rapport financier — %s' % contexte['titre'])
    doc.build(story, onFirstPage=entete, onLaterPages=entete)
    return buf.getvalue()


def exporter_pdf(contexte, request):
    response = HttpResponse(_pdf(contexte, request), content_type='application/pdf')
    response['Content-Disposition'] = 'inline; filename="rapport_%s.pdf"' % contexte['code']
    return response


def exporter_excel(contexte, request):
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook(); ws = wb.active; ws.title = contexte['titre'][:31]
    ws.append([contexte['titre']]); ws.cell(1, 1).font = Font(bold=True, size=13)
    ws.append(['Période', contexte['periode_libelle'], str(contexte['debut']), str(contexte['fin'])])
    for k, v in contexte['cards']:
        ws.append([str(k), str(v)])
    ws.append([])
    ws.append(contexte['columns'])
    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True); cell.fill = PatternFill('solid', fgColor='DDE3EA')
    for row in contexte['rows']:
        ws.append(row)
    ws.append([])
    if contexte.get('note'): ws.append([contexte['note']])
    buf = BytesIO(); wb.save(buf)
    response = HttpResponse(buf.getvalue(),
                            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = 'attachment; filename="rapport_%s.xlsx"' % contexte['code']
    return response
