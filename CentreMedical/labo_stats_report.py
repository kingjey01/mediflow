# -*- coding: utf-8 -*-
"""RAPPORT STATISTIQUE DU LABORATOIRE — PDF INSTITUTIONNEL.

Ce module ne dessine PAS son propre en-tête : il passe par `rapport_theme` et
`report_logo`, exactement comme les autres rapports du projet. Le logo, la
mention du document et le CACHET de la société viennent donc du système commun
(`dessiner_entete_et_pied`), et un changement de charte se répercute ici sans
retoucher ce fichier.

Les données sont celles du tableau de bord (`construire_labo_stats`) : mêmes
filtres, mêmes cartes, mêmes classements. Aucune requête métier n'est
réécrite, aucun statut n'est inventé.
"""
from io import BytesIO
from xml.sax.saxutils import escape

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from .rapport_theme import (dessiner_entete_et_pied, marge_haute,
                            styles_de_base)
from .report_logo import logo_de

TITRE = 'RAPPORT — LABORATOIRE'


def _p(texte, style):
    return Paragraph(escape('' if texte is None else str(texte)), style)


def _libelle(qs, identifiant, attribut='designation'):
    """Nom lisible d'un filtre, sans requête supplémentaire (queryset fourni)."""
    if not identifiant:
        return ''
    for objet in qs or []:
        if str(objet.pk) == str(identifiant):
            if attribut == 'utilisateur':
                return (objet.get_full_name() or objet.username)
            return getattr(objet, attribut, '') or ''
    return ''


def _tableau(entetes, lignes, largeur, ratios, styles, total=None):
    donnees = [[_p(h, styles['petit_b']) for h in entetes]]
    donnees += lignes
    if total:
        donnees.append(total)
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


def generer_rapport_pdf(contexte, request):
    """PDF de synthèse (et détail de la carte sélectionnée, s'il y en a une)."""
    base = styles_de_base()
    titre = ParagraphStyle('LaboTitre', parent=base['TitreDocument'],
                           fontSize=14, leading=17, alignment=TA_CENTER)
    meta = ParagraphStyle('LaboMeta', parent=base['Normal'],
                          fontName='Helvetica', fontSize=8, leading=11)
    section = ParagraphStyle('LaboSection', parent=base['SousTitre'],
                             fontSize=10, leading=13)
    petit = ParagraphStyle('LaboPetit', parent=base['Normal'],
                           fontName='Helvetica', fontSize=7, leading=9)
    petit_b = ParagraphStyle('LaboPetitB', parent=petit,
                             fontName='Helvetica-Bold')
    total_style = ParagraphStyle('LaboTotal', parent=petit,
                                 fontName='Helvetica-Bold', alignment=TA_RIGHT)
    styles = {'petit': petit, 'petit_b': petit_b, 'total': total_style}

    pagesize = landscape(A4)
    largeur = pagesize[0] - 2.4 * cm
    cartes = contexte.get('cartes') or {}
    statuts = contexte.get('statuts') or {}
    succursale = getattr(request.user, 'surcu', None)
    societe = (getattr(succursale, 'societe', None)
               if succursale is not None else None)
    nom_societe = ((getattr(societe, 'libelle', '') or '').strip()
                   if societe is not None else '')
    nom_succursale = ((getattr(succursale, 'designation', '') or '').strip()
                      if succursale is not None else '')

    categorie = _libelle(contexte.get('categories'),
                         contexte.get('categorie_id'))
    service = _libelle(contexte.get('services'), contexte.get('service_id'))
    utilisateur = _libelle(contexte.get('utilisateurs'),
                           contexte.get('utilisateur_id'), 'utilisateur')

    story = [
        Paragraph(TITRE, titre),
        Spacer(1, 6),
        Paragraph('Établissement : <b>%s</b> — Succursale : <b>%s</b>' % (
            escape(nom_societe or '—'), escape(nom_succursale or '—')), meta),
        Paragraph('Période : <b>%s</b> — Catégorie : <b>%s</b> — Service : '
                  '<b>%s</b> — Utilisateur : <b>%s</b>' % (
                      escape(contexte.get('periode_libelle', '') or '—'),
                      escape(categorie or 'Toutes'),
                      escape(service or 'Tous'),
                      escape(utilisateur or 'Tous')), meta),
        Paragraph('Généré le %s par <b>%s</b>' % (
            escape(timezone.localtime().strftime('%d/%m/%Y à %H:%M')),
            escape(request.user.get_full_name() or request.user.username)),
            meta),
        Spacer(1, 8),
        Paragraph('INDICATEURS', section),
    ]

    indicateurs = [
        ('Examens du jour', cartes.get('jour', 0)),
        ('Examens demandés', cartes.get('demandes', 0)),
        ('Examens effectués', cartes.get('effectues', 0)),
        ('Examens en attente', cartes.get('en_attente', 0)),
        ('Examens en cours', cartes.get('en_cours', 0)),
        ('Résultats disponibles', cartes.get('disponibles', 0)),
        ('Attente de validation', cartes.get('validation', 0)),
        ('Examens annulés', cartes.get('annules', 0)),
    ]
    ind_lignes = []
    for index in range(0, len(indicateurs), 2):
        gauche = indicateurs[index]
        droite = (indicateurs[index + 1] if index + 1 < len(indicateurs)
                  else ('', ''))
        ind_lignes.append([
            _p(gauche[0], petit), _p(gauche[1], petit_b),
            _p(droite[0], petit), _p(droite[1], petit_b),
        ])
    story.append(_tableau(['Indicateur', 'Valeur', 'Indicateur', 'Valeur'],
                          ind_lignes, largeur,
                          [0.32, 0.18, 0.32, 0.18], styles))
    story.append(Spacer(1, 8))

    # ── RÉPARTITION PAR STATUT ──────────────────────────────────────────
    if statuts.get('labels'):
        story.append(Paragraph('RÉPARTITION PAR STATUT', section))
        lignes = [[_p(libelle, petit), _p(valeur, petit_b)]
                  for libelle, valeur in zip(statuts.get('labels', []),
                                             statuts.get('valeurs', []))]
        story.append(_tableau(['Statut', 'Nombre'], lignes, largeur,
                              [0.75, 0.25], styles))
        story.append(Spacer(1, 8))

    # ── ÉVOLUTION ───────────────────────────────────────────────────────
    evolution = contexte.get('evolution') or {}
    if evolution.get('labels'):
        story.append(Paragraph('ÉVOLUTION DES EXAMENS (%s)' % (
            str(contexte.get('granularite', '')).upper()), section))
        lignes = []
        for index, libelle in enumerate(evolution.get('labels', [])):
            lignes.append([
                _p(libelle, petit),
                _p(evolution.get('demandes', [])[index], petit_b),
                _p(evolution.get('effectues', [])[index], petit_b),
            ])
        story.append(_tableau(['Période', 'Demandés', 'Effectués'], lignes,
                              largeur, [0.6, 0.2, 0.2], styles))
        story.append(Spacer(1, 8))

    # ── CLASSEMENTS ─────────────────────────────────────────────────────
    def classement(titre_section, entete, lignes, cles, ratios):
        story.append(Paragraph(titre_section, section))
        corps = [[_p(ligne.get(cles[0]) or '—', petit),
                  _p(ligne.get(cles[1]) or 0, petit_b)] for ligne in lignes]
        if not corps:
            corps = [[_p('Aucune donnée.', petit), _p('', petit)]]
        story.append(_tableau([entete[0], entete[1]], corps, largeur,
                              ratios, styles))
        story.append(Spacer(1, 8))

    classement('EXAMENS LES PLUS DEMANDÉS', ['Examen', 'Nombre'],
               contexte.get('top_demandes') or [],
               ('examen__examen', 'n'), [0.8, 0.2])
    classement('EXAMENS LES PLUS EFFECTUÉS', ['Examen', 'Nombre'],
               contexte.get('top_effectues') or [],
               ('examen__examen', 'n'), [0.8, 0.2])
    classement('SERVICES LES PLUS DEMANDEURS', ['Service', 'Nombre'],
               contexte.get('top_services') or [],
               ('consultation__service_soin__designation', 'n'), [0.8, 0.2])
    classement('ACTIVITÉ DES UTILISATEURS DU LABORATOIRE',
               ['Utilisateur', 'Examens traités'],
               contexte.get('activite_users') or [], ('nom', 'n'),
               [0.8, 0.2])

    # ── DÉTAIL DE LA CARTE SÉLECTIONNÉE ─────────────────────────────────
    if contexte.get('detail_code'):
        story.append(Paragraph('DÉTAIL — %s' % (
            contexte.get('detail_titre') or ''), section))
        entetes = ['Patient', 'Examen', 'Catégorie', 'Service', 'Demandé le',
                   'Statut', 'Motif', 'Validé le', 'Agent', 'Résultat']
        lignes = []
        for ligne in contexte.get('detail_rows') or []:
            lignes.append([
                _p(ligne.get('patient'), petit),
                _p(ligne.get('examen'), petit),
                _p(ligne.get('categorie'), petit),
                _p(ligne.get('service'), petit),
                _p(ligne.get('date_demande'), petit),
                _p(ligne.get('statut'), petit),
                _p(ligne.get('motif') or '—', petit),
                _p(ligne.get('date_validation') or '—', petit),
                _p(ligne.get('agent') or '—', petit),
                _p((ligne.get('resultat') or '—')[:200], petit),
            ])
        if not lignes:
            lignes = [[_p('Aucun examen pour ces filtres.', petit)] +
                      [_p('', petit)] * 9]
        total = [_p('TOTAL', styles['petit_b'])] + [_p('', petit)] * 8 + [
            Paragraph('%s examen(s)' % contexte.get('detail_total', 0),
                      total_style)]
        table = Table([[ _p(h, petit_b) for h in entetes]] + lignes + [total],
                      colWidths=[largeur * r for r in
                                 [0.09, 0.10, 0.09, 0.09, 0.10, 0.07,
                                  0.09, 0.10, 0.10, 0.17]],
                      repeatRows=1)
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#DDE3EA')),
            ('GRID', (0, 0), (-1, -1), 0.3, colors.HexColor('#9AA5B1')),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#EEF1F5')),
            ('TOPPADDING', (0, 0), (-1, -1), 1.5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 1.5),
            ('LEFTPADDING', (0, 0), (-1, -1), 2),
            ('RIGHTPADDING', (0, 0), (-1, -1), 2),
        ]))
        story.append(table)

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
        # EN-TÊTE, LOGO, PIED ET CACHET : le mécanisme COMMUN des rapports.
        dessiner_entete_et_pied(
            canvas, document, succursale, logo=logo,
            mention='Laboratoire')

    doc.build(story, onFirstPage=entete_pied, onLaterPages=entete_pied)
    return buffer.getvalue()
