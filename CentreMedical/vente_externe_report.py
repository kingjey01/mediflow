# -*- coding: utf-8 -*-
"""FACTURE DE VENTE EXTERNE — PHARMACIE (tâche 134).

Le document lit LA VENTE ET SES LIGNES, jamais le catalogue courant : les
désignations, emballages et prix ont été figés à la validation. Une facture
réimprimée plus tard reste identique.

MÉCANISME EXISTANT : `rapport_theme` (styles, en-tête, pied) et `report_logo`
(logo, cachet). Aucune nouvelle bibliothèque.
"""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from .rapport_theme import (THEME_GRAY, THEME_LIGHT,
                            dessiner_entete_et_pied, marge_haute,
                            styles_de_base)
from .report_logo import logo_de


def _nombre(valeur):
    try:
        return '{:,.2f}'.format(float(valeur or 0)).replace(',', ' ')
    except (TypeError, ValueError):
        return '0,00'


def _tableau(entetes, lignes, largeurs, petit, alignements=None):
    donnees = [[Paragraph('<b>%s</b>' % escape(str(entete)), petit)
                for entete in entetes]]
    for ligne in lignes:
        donnees.append([Paragraph(escape('' if valeur is None else str(valeur)),
                                  petit) for valeur in ligne])
    tableau = Table(donnees, colWidths=largeurs, repeatRows=1)
    style = [
        ('BACKGROUND', (0, 0), (-1, 0), THEME_LIGHT),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#B7C3D0')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 3),
        ('RIGHTPADDING', (0, 0), (-1, -1), 3),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
    ]
    for colonne in (alignements or []):
        style.append(('ALIGN', (colonne, 1), (colonne, -1), 'RIGHT'))
    tableau.setStyle(TableStyle(style))
    return tableau


def generer_facture_pdf(vente):
    """Construit le PDF de la facture et renvoie ses octets."""
    base = styles_de_base()
    normal = ParagraphStyle('FactNormal', parent=base['Normal'],
                            fontName='Helvetica', fontSize=9, leading=12)
    petit = ParagraphStyle('FactPetit', parent=base['Normal'],
                           fontName='Helvetica', fontSize=8, leading=10)
    centre = ParagraphStyle('FactCentre', parent=base['Normal'],
                            fontName='Helvetica-Bold', fontSize=11,
                            leading=14, alignment=TA_CENTER)
    droite = ParagraphStyle('FactDroite', parent=normal, alignment=TA_RIGHT)
    note = ParagraphStyle('FactNote', parent=base['Normal'],
                          fontName='Helvetica-Oblique', fontSize=8,
                          leading=10, textColor=THEME_GRAY)

    largeur = A4[0] - 3 * cm
    story = []

    story.append(Paragraph('PHARMACIE — VENTE EXTERNE', centre))
    story.append(Paragraph("<u><b>FACTURE</b></u>", base['TitreDocument']))
    story.append(Paragraph('Référence : <b>%s</b>'
                           % escape(vente.reference), droite))
    story.append(Paragraph('Date : %s'
                           % vente.created_at.strftime('%d/%m/%Y %H:%M'),
                           droite))
    if vente.user:
        nom_user = (vente.user.get_full_name()
                    or getattr(vente.user, 'username', '') or '')
        story.append(Paragraph('Vendeur : %s' % escape(nom_user), droite))
    if vente.annulee:
        story.append(Paragraph(
            '<font color="#B22222"><b>VENTE ANNULÉE</b> le %s — motif : %s</font>'
            % (vente.date_annulation.strftime('%d/%m/%Y %H:%M')
               if vente.date_annulation else '',
               escape(vente.motif_annulation or '')),
            droite))
    story.append(Spacer(1, 10))

    # --- Identification de l'acheteur ------------------------------------
    if vente.patient:
        numero = (vente.patient.email or '').strip()
        if '@' in numero:
            numero = ''
        acheteur = [
            ['Acheteur', vente.acheteur_nom or '—'],
            ['Patient', vente.patient.nom or '—'],
            ['N° dossier', numero or '—'],
            ['Succursale', (vente.sirccussal.designation
                            if vente.sirccussal else '—')],
        ]
    else:
        acheteur = [
            ['Acheteur', vente.acheteur_nom or '—'],
            ['Type', 'Acheteur externe (sans dossier patient)'],
            ['Succursale', (vente.sirccussal.designation
                            if vente.sirccussal else '—')],
        ]
    story.append(_tableau(['Identification', 'Information'], acheteur,
                          [largeur * 0.30, largeur * 0.70], petit))
    story.append(Spacer(1, 10))

    # --- Lignes ----------------------------------------------------------
    lignes = []
    for index, ligne in enumerate(vente.lignes.all(), start=1):
        lignes.append([
            index,
            ligne.designation or '—',
            (ligne.emballage.designation
             if ligne.emballage else '—'),
            _nombre(ligne.quantite),
            _nombre(ligne.prix_unitaire_cdf),
            _nombre(ligne.prix_unitaire_usd),
            _nombre(ligne.sous_total_cdf),
            _nombre(ligne.sous_total_usd),
        ])
    story.append(_tableau(
        ['#', 'Médicament', 'Emballage', 'Qté', 'PU CDF', 'PU USD',
         'S/T CDF', 'S/T USD'],
        lignes,
        [largeur * 0.05, largeur * 0.30, largeur * 0.16, largeur * 0.08,
         largeur * 0.10, largeur * 0.10, largeur * 0.11, largeur * 0.10],
        petit,
        alignements=[0, 3, 4, 5, 6, 7]))
    story.append(Spacer(1, 10))

    # --- Totaux et paiement ----------------------------------------------
    totaux = [
        ['Total à payer en CDF', _nombre(vente.total_cdf) + ' CDF'],
        ['Total à payer en USD', _nombre(vente.total_usd) + ' USD'],
        ['Taux appliqué', _nombre(vente.taux)],
        ['Devise du paiement', vente.devise_paiement],
        ['Montant payé', _nombre(vente.montant_paye) + ' '
                         + vente.devise_paiement],
        ['Solde restant', '0,00 — paiement intégral'],
    ]
    story.append(_tableau(['Paiement', 'Valeur'], totaux,
                          [largeur * 0.55, largeur * 0.45], petit,
                          alignements=[1]))
    story.append(Spacer(1, 8))
    story.append(Paragraph(
        "Vente comptant, payable intégralement à la validation. Aucun crédit, "
        "aucun paiement partiel et aucun solde restant ne sont autorisés. "
        "Une vente validée est verrouillée ; seule une annulation motivée peut "
        "la corriger, et elle conserve l'intégralité de l'historique.",
        note))

    succursale = vente.sirccussal
    logo = logo_de(succursale)
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        leftMargin=1.5 * cm, rightMargin=1.5 * cm,
        topMargin=marge_haute(), bottomMargin=3.4 * cm,
        pageCompression=0,
        title="Facture %s" % vente.reference,
        author='Zola Médical',
    )

    def entete_pied(canvas, document):
        # L'en-tête porte le LOGO ; le pied porte le CACHET de la société.
        dessiner_entete_et_pied(canvas, document, succursale, logo=logo,
                                mention='Facture — Vente externe')

    doc.build(story, onFirstPage=entete_pied, onLaterPages=entete_pied)
    pdf = buffer.getvalue()
    buffer.close()
    return pdf
