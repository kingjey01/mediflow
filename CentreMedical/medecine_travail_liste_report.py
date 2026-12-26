# -*- coding: utf-8 -*-
"""LISTES DÉTAILLÉES IMPRIMABLES — MÉDECINE DU TRAVAIL (tâche 138).

Chaque liste reprend EXACTEMENT les colonnes et les lignes du DataTable, avec
les mêmes filtres et la même recherche. L'impression porte sur TOUS les
résultats filtrés, pas seulement la page affichée.

MÉCANISME EXISTANT : `rapport_theme` (styles, en-tête, pied) et `report_logo`
(logo, cachet). Aucune bibliothèque nouvelle, aucun système parallèle.
"""
from io import BytesIO
from xml.sax.saxutils import escape

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from .medecine_travail_stats import COLONNES_LISTE, LIBELLES_LISTE
from .rapport_theme import (THEME_GRAY, THEME_LIGHT,
                            dessiner_entete_et_pied, marge_haute,
                            styles_de_base)
from .report_logo import logo_de


LARGEURS = {
    'travailleurs': [0.34, 0.12, 0.10, 0.22, 0.22],
    'affectations': [0.15, 0.24, 0.14, 0.18, 0.14, 0.15],
    'fiches': [0.15, 0.24, 0.14, 0.18, 0.14, 0.15],
    'visites': [0.14, 0.10, 0.28, 0.26, 0.22],
}


def generer_liste_pdf(request, type_liste, lignes, contexte):
    """PDF d'une liste, à partir des lignes DÉJÀ filtrées par le serveur."""
    type_liste = type_liste if type_liste in COLONNES_LISTE else 'travailleurs'
    colonnes = COLONNES_LISTE[type_liste]
    libelle = LIBELLES_LISTE.get(type_liste, 'Liste')

    base = styles_de_base()
    normal = ParagraphStyle('ListeNormal', parent=base['Normal'],
                            fontName='Helvetica', fontSize=9, leading=12)
    petit = ParagraphStyle('ListePetit', parent=base['Normal'],
                           fontName='Helvetica', fontSize=8, leading=10)
    centre = ParagraphStyle('ListeCentre', parent=base['Normal'],
                            fontName='Helvetica-Bold', fontSize=11,
                            leading=14, alignment=TA_CENTER)
    filtre = ParagraphStyle('ListeFiltre', parent=base['Normal'],
                            fontName='Helvetica', fontSize=8.5, leading=11,
                            textColor=THEME_GRAY)

    largeur = A4[0] - 3 * cm
    story = []

    story.append(Paragraph('MÉDECINE DU TRAVAIL', centre))
    story.append(Paragraph("<u><b>LISTE DES %s</b></u>" % libelle.upper(),
                           base['TitreDocument']))

    utilisateur = (request.user.get_full_name()
                   or getattr(request.user, 'username', '') or '')
    quand = timezone.localtime()
    story.append(Paragraph(
        'Édité le %s à %s par %s' % (quand.strftime('%d/%m/%Y'),
                                     quand.strftime('%H:%M'),
                                     escape(utilisateur)), filtre))
    if contexte.get('portee'):
        story.append(Paragraph('• ' + escape(contexte['portee']), filtre))
    for ligne in (contexte.get('resume_filtres') or []):
        story.append(Paragraph('• ' + escape(ligne), filtre))
    if contexte.get('recherche'):
        story.append(Paragraph('• Recherche : %s'
                               % escape(contexte['recherche']), filtre))
    story.append(Spacer(1, 8))

    entetes = [Paragraph('<b>%s</b>' % escape(titre), petit)
               for _cle, titre in colonnes]
    donnees = [entetes]
    for ligne in lignes:
        donnees.append([
            Paragraph(escape('' if ligne.get(cle) is None
                             else str(ligne.get(cle))), petit)
            for cle, _titre in colonnes
        ])

    if len(donnees) == 1:
        story.append(Paragraph('Aucun résultat pour ces filtres.', normal))
    else:
        largeurs = [largeur * ratio for ratio in LARGEURS[type_liste]]
        tableau = Table(donnees, colWidths=largeurs, repeatRows=1)
        tableau.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), THEME_LIGHT),
            ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#B7C3D0')),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 3),
            ('RIGHTPADDING', (0, 0), (-1, -1), 3),
            ('TOPPADDING', (0, 0), (-1, -1), 2),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ]))
        story.append(tableau)

    story.append(Spacer(1, 6))
    story.append(Paragraph('Total : %s ligne(s).' % len(lignes), filtre))

    succursale = getattr(request.user, 'surcu', None)
    logo = logo_de(succursale)
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        leftMargin=1.5 * cm, rightMargin=1.5 * cm,
        topMargin=marge_haute(), bottomMargin=3.4 * cm,
        pageCompression=0,
        title='%s — Médecine du travail' % libelle,
        author=utilisateur or 'Zola Médical',
    )

    def entete_pied(canvas, document):
        # En-tête : logo. Pied : cachet et coordonnées de la société.
        dessiner_entete_et_pied(canvas, document, succursale, logo=logo,
                                mention='Liste — Médecine du travail')

    doc.build(story, onFirstPage=entete_pied, onLaterPages=entete_pied)
    pdf = buffer.getvalue()
    buffer.close()
    return pdf
