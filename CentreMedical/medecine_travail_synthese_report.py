# -*- coding: utf-8 -*-
"""SYNTHÈSE IMPRIMABLE — STATISTIQUES DE MÉDECINE DU TRAVAIL (tâche 134).

CE MODULE NE CALCULE RIEN : il imprime le dictionnaire déjà produit par
`medecine_travail_stats.statistiques()`, donc les chiffres du papier sont
exactement ceux de l'écran, filtres compris.

MÉCANISME EXISTANT : ReportLab, `rapport_theme` pour les styles, l'en-tête et
le pied, `report_logo` pour le LOGO et le CACHET de la société.

LE RAPPORT EST TEXTUEL : tableaux et indicateurs uniquement. Les graphiques de
l'écran ne sont volontairement pas repris sur le papier.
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

from .rapport_theme import (THEME_GRAY, THEME_LIGHT,
                            dessiner_entete_et_pied, marge_haute,
                            styles_de_base)
from .report_logo import logo_de


def _tableau(entetes, lignes, largeurs, petit):
    """Tableau sobre, même palette que les autres rapports."""
    donnees = [[Paragraph('<b>%s</b>' % escape(str(entete)), petit)
                for entete in entetes]]
    for ligne in lignes:
        donnees.append([Paragraph(escape('' if valeur is None else str(valeur)),
                                  petit) for valeur in ligne])
    tableau = Table(donnees, colWidths=largeurs, repeatRows=1)
    tableau.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), THEME_LIGHT),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#B7C3D0')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 4),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
    ]))
    return tableau


def generer_synthese_pdf(request, donnees):
    """Construit le PDF et renvoie ses octets.

    `donnees` est la sortie de `medecine_travail_stats.statistiques()` : le
    rapport ne recalcule ni ne réinterprète aucun chiffre.
    """
    base = styles_de_base()
    normal = ParagraphStyle('SynthNormal', parent=base['Normal'],
                            fontName='Helvetica', fontSize=9, leading=12)
    petit = ParagraphStyle('SynthPetit', parent=base['Normal'],
                           fontName='Helvetica', fontSize=8, leading=10)
    centre = ParagraphStyle('SynthCentre', parent=base['Normal'],
                            fontName='Helvetica-Bold', fontSize=11,
                            leading=14, alignment=TA_CENTER)
    sous_titre = ParagraphStyle('SynthSousTitre', parent=base['SousTitre'],
                                fontSize=10, spaceBefore=10, spaceAfter=4)
    filtre = ParagraphStyle('SynthFiltre', parent=base['Normal'],
                            fontName='Helvetica', fontSize=8.5, leading=11,
                            textColor=THEME_GRAY)

    largeur = A4[0] - 3 * cm
    story = []

    story.append(Paragraph('MÉDECINE DU TRAVAIL', centre))
    story.append(Paragraph('<u><b>SYNTHÈSE DES STATISTIQUES D\'APTITUDE</b></u>',
                           base['TitreDocument']))
    utilisateur = (request.user.get_full_name()
                   or getattr(request.user, 'username', '') or '')
    quand = timezone.localtime()
    story.append(Paragraph(
        'Édité le %s à %s par %s' % (quand.strftime('%d/%m/%Y'),
                                     quand.strftime('%H:%M'), escape(utilisateur)),
        filtre))
    story.append(Spacer(1, 4))
    if donnees.get('portee'):
        story.append(Paragraph('• ' + escape(donnees['portee']), filtre))
    for ligne in (donnees.get('resume_filtres') or []):
        story.append(Paragraph('• ' + escape(ligne), filtre))
    story.append(Spacer(1, 10))

    # --- 1. Décisions d'aptitude -----------------------------------------
    story.append(Paragraph('1. Décisions d\'aptitude', sous_titre))
    decisions = donnees.get('decisions') or []
    story.append(_tableau(
        ['Décision', 'Travailleurs'],
        [[d['libelle'], d['travailleurs']] for d in decisions],
        [largeur * 0.72, largeur * 0.28], petit))

    # --- 2. Catégories ----------------------------------------------------
    story.append(Paragraph('2. Catégories de patients et formations', sous_titre))
    categories = donnees.get('categories') or []
    story.append(_tableau(
        ['Catégorie', 'Travailleurs', 'Consultations'],
        [[c['designation'], c['travailleurs'], c['consultations']]
         for c in categories],
        [largeur * 0.60, largeur * 0.20, largeur * 0.20], petit))

    # --- 3. Effectifs -----------------------------------------------------
    story.append(Paragraph('3. Effectifs et consultations', sous_titre))
    effectifs = donnees.get('effectifs') or {}
    story.append(_tableau(
        ['Indicateur', 'Valeur'],
        # TÂCHE 137 — « Travailleurs examinés » est retirée : elle n'apportait
        # pas d'information distincte du total des travailleurs.
        [['Affectations', effectifs.get('affectations', 0)],
         ['Fiches de consultation', effectifs.get('fiches', 0)],
         ['Visites médicales', effectifs.get('visites', 0)]],
        [largeur * 0.72, largeur * 0.28], petit))

    # --- 4. Sexe, âge, profession ----------------------------------------
    story.append(Paragraph('4. Répartition par sexe, âge et profession',
                           sous_titre))
    sexes = donnees.get('sexe') or []
    ages = donnees.get('ages') or []
    story.append(_tableau(
        ['Sexe', 'Travailleurs'],
        [[s['libelle'], s['n']] for s in sexes],
        [largeur * 0.72, largeur * 0.28], petit))
    story.append(Spacer(1, 4))
    story.append(_tableau(
        ['Tranche d\'âge', 'Travailleurs'],
        [[a['libelle'], a['n']] for a in ages],
        [largeur * 0.72, largeur * 0.28], petit))

    professions = (donnees.get('professions') or [])[:15]
    story.append(Spacer(1, 4))
    story.append(_tableau(
        ['Profession / fonction', 'Travailleurs'],
        [[p['profession'], p['n']] for p in professions],
        [largeur * 0.72, largeur * 0.28], petit))

    # --- 5. Motifs --------------------------------------------------------
    story.append(Paragraph('5. Visites médicales par motif', sous_titre))
    motifs = donnees.get('motifs') or []
    story.append(_tableau(
        ['Motif', 'Travailleurs', 'Visites'],
        [[m['designation'], m['travailleurs'], m['visites']] for m in motifs],
        [largeur * 0.60, largeur * 0.20, largeur * 0.20], petit))

    # --- 6. Évolution -----------------------------------------------------
    story.append(Paragraph('6. Évolution des visites dans le temps', sous_titre))
    evolution = donnees.get('evolution') or []
    if evolution:
        story.append(_tableau(
            ['Mois', 'Visites'],
            [[e['mois'], e['n']] for e in evolution],
            [largeur * 0.72, largeur * 0.28], petit))
    else:
        story.append(Paragraph('Aucune visite sur la période.', petit))

    story.append(Spacer(1, 10))
    story.append(Paragraph(
        'Document établi à partir des fiches d\'aptitude validées et des '
        'passages réellement enregistrés. Les fiches non validées ne sont pas '
        'comptées comme décisions médicales.', filtre))

    succursale = getattr(request.user, 'surcu', None)
    logo = logo_de(succursale)
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        leftMargin=1.5 * cm, rightMargin=1.5 * cm,
        topMargin=marge_haute(), bottomMargin=3.4 * cm,
        pageCompression=0,
        title="Synthèse — Médecine du travail",
        author=utilisateur or 'Zola Médical',
    )

    def entete_pied(canvas, document):
        # LE PIED INCLUT LE CACHET DE LA SOCIÉTÉ (comportement par défaut de
        # `dessiner_pied_de_page`) ; l'en-tête porte le LOGO.
        dessiner_entete_et_pied(canvas, document, succursale, logo=logo,
                                mention='Synthèse — Médecine du travail')

    doc.build(story, onFirstPage=entete_pied, onLaterPages=entete_pied)
    pdf = buffer.getvalue()
    buffer.close()
    return pdf
