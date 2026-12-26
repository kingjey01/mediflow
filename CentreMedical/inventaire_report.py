# -*- coding: utf-8 -*-
"""RAPPORT D'INVENTAIRE PHYSIQUE — PHARMACIE.

L'en-tête, le logo, le pied de page et le cachet viennent du système commun
(`rapport_theme` / `report_logo`), comme pour les autres rapports. Le document
ne lit que l'inventaire et ses lignes déjà enregistrés : aucune écriture.
"""
from io import BytesIO
from xml.sax.saxutils import escape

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

TITRE = "INVENTAIRE PHYSIQUE — PHARMACIE"


def _p(texte, style):
    return Paragraph(escape('' if texte is None else str(texte)), style)


def _nombre(valeur):
    if valeur is None:
        return '—'
    return '%g' % float(valeur)


def _date(valeur):
    return valeur.strftime('%d/%m/%Y') if valeur else '—'


def _date_heure(valeur):
    if not valeur:
        return '—'
    return valeur.strftime('%d/%m/%Y %H:%M')


def generer_inventaire_pdf(inventaire, request):
    base = styles_de_base()
    titre = ParagraphStyle('InvTitre', parent=base['TitreDocument'],
                           fontSize=14, leading=17, alignment=TA_CENTER)
    meta = ParagraphStyle('InvMeta', parent=base['Normal'],
                          fontName='Helvetica', fontSize=8, leading=11)
    section = ParagraphStyle('InvSection', parent=base['SousTitre'],
                             fontSize=10, leading=13)
    petit = ParagraphStyle('InvPetit', parent=base['Normal'],
                           fontName='Helvetica', fontSize=7, leading=9)
    petit_b = ParagraphStyle('InvPetitB', parent=petit,
                             fontName='Helvetica-Bold')
    total = ParagraphStyle('InvTotal', parent=petit,
                           fontName='Helvetica-Bold', alignment=TA_RIGHT)

    # 6 colonnes utiles : le rapport tient en PORTRAIT (règle commune).
    pagesize = A4
    largeur = pagesize[0] - 2.4 * cm
    lignes = list(inventaire.lignes.select_related(
        'article', 'emballage').order_by('article__designation', 'id'))
    comptees = [l for l in lignes if l.quantite_physique is not None]
    excedents = [l for l in comptees if (l.ecart or 0) > 0]
    deficits = [l for l in comptees if (l.ecart or 0) < 0]
    conformes = [l for l in comptees if (l.ecart or 0) == 0]
    total_ecart = sum(float(l.ecart or 0) for l in comptees)

    story = [
        Paragraph(TITRE, titre),
        Spacer(1, 6),
        Paragraph('Référence : <b>%s</b> — Date : <b>%s</b> — Statut : '
                  '<b>%s</b>' % (
                      escape(inventaire.reference or '—'),
                      escape(_date(inventaire.date_inventaire)),
                      escape(inventaire.get_statut_display())), meta),
        Paragraph('Responsable : <b>%s</b> — Validé par : <b>%s</b> — '
                  'Validation : <b>%s</b>' % (
                      escape(getattr(inventaire.responsable, 'username', '—')
                             or '—'),
                      escape(getattr(inventaire.valide_par, 'username', '—')
                             or '—'),
                      escape(_date_heure(inventaire.date_validation))), meta),
        Spacer(1, 8),
        Paragraph('RÉSULTAT GLOBAL', section),
    ]

    resume = [
        ['Produits recensés', str(len(lignes))],
        ['Produits comptés', str(len(comptees))],
        ['Produits sans écart', str(len(conformes))],
        ['Excédents', str(len(excedents))],
        ['Déficits', str(len(deficits))],
        ['Écart total (quantités)', _nombre(total_ecart)],
    ]
    resume_table = Table(
        [[_p(a, petit_b), _p(b, petit)] for a, b in resume],
        colWidths=[largeur * 0.25, largeur * 0.25])
    resume_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#EEF1F5')),
        ('GRID', (0, 0), (-1, -1), 0.35, colors.HexColor('#9AA5B1')),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
    ]))
    story += [resume_table, Spacer(1, 8),
              Paragraph('DÉTAIL DU COMPTAGE', section)]

    entetes = ['Produit', 'Conditionnement', 'Stock théorique',
               'Stock physique', 'Écart', 'Type']
    donnees = [[_p(h, petit_b) for h in entetes]]
    for ligne in lignes:
        produit = (ligne.article.designation if ligne.article else '—')
        conditionnement = (ligne.emballage.designation
                           if ligne.emballage else '—')
        donnees.append([
            _p(produit, petit),
            _p(conditionnement, petit),
            _p(_nombre(ligne.quantite_theorique), petit),
            _p(_nombre(ligne.quantite_physique), petit),
            _p(_nombre(ligne.ecart), petit),
            _p(ligne.type_ecart, petit),
        ])
    if len(donnees) == 1:
        donnees.append([_p('Aucune ligne.', petit)] +
                       [_p('', petit)] * 5)
    table = Table(donnees, colWidths=[largeur * r for r in
                                      [0.34, 0.20, 0.12, 0.12, 0.10, 0.12]],
                  repeatRows=1)
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#DDE3EA')),
        ('GRID', (0, 0), (-1, -1), 0.3, colors.HexColor('#9AA5B1')),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('ALIGN', (2, 1), (4, -1), 'RIGHT'),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ('LEFTPADDING', (0, 0), (-1, -1), 3),
        ('RIGHTPADDING', (0, 0), (-1, -1), 3),
    ]))
    story.append(table)

    # Un mouvement concurrent peut avoir changé le stock entre l'ouverture et
    # la validation : l'ajustement a alors été calculé sur le stock COURANT.
    # On le signale, sans réécrire le stock théorique d'origine.
    modifiees = [
        l for l in comptees
        if l.quantite_theorique_validation is not None
        and abs(float(l.quantite_theorique_validation)
                - float(l.quantite_theorique or 0)) > 0.0001
    ]
    if modifiees:
        story += [Spacer(1, 6), Paragraph(
            "%s ligne(s) ont vu leur stock théorique évoluer entre l'ouverture "
            "et la validation : l'ajustement a été calculé sur le stock courant "
            "au moment de la validation." % len(modifiees), meta)]

    if inventaire.notes:
        story += [Spacer(1, 8),
                  Paragraph('Observations : %s' % escape(inventaire.notes),
                            meta)]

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
            mention="Inventaire physique — Pharmacie")

    doc.build(story, onFirstPage=entete_pied, onLaterPages=entete_pied)
    return buffer.getvalue()
