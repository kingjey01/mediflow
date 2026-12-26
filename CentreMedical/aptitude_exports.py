# -*- coding: utf-8 -*-
"""RAPPORTS EXPORTABLES — STATISTIQUES D'APTITUDE PHYSIQUE (tâche 150).

Deux documents PDF, construits à partir des MÊMES filtres que l'écran de
statistiques :

  * rapport des identités des patients du périmètre ;
  * rapport des recommandations réellement enregistrées dans les fiches.

Aucun modèle n'est modifié. Les identités viennent de `Patient`, les
recommandations de `FicheAptitudePhysique`. Le mécanisme d'impression est celui
de `medecine_travail_liste_report` : `rapport_theme` et `report_logo`.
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

from .medecine_travail_stats import (consultations_aptitude, lire_filtres,
                                     restreindre_periode, _resume_filtres)
from .models import FicheAptitudePhysique
from .rapport_theme import (THEME_GRAY, THEME_LIGHT,
                            dessiner_entete_et_pied, marge_haute,
                            styles_de_base)
from .report_logo import logo_de
from .views import _age_texte


def _filtres_periode(request):
    filtres = lire_filtres(request)
    base = consultations_aptitude(request.user, filtres)
    periode = restreindre_periode(base, filtres['debut'], filtres['fin'])
    return filtres, periode


def _identites(request):
    """Une ligne par patient, avec la consultation la plus récente du périmètre.

    `select_related('patient')` évite une requête par ligne ; le dictionnaire
    dédoublonne par patient sans perdre le numéro de dossier de la dernière
    consultation.
    """
    _filtres, periode = _filtres_periode(request)
    consultations = (periode.select_related('patient')
                     .order_by('patient__nom', 'patient_id', '-created_at', '-id'))
    par_patient = {}
    for consultation in consultations:
        patient = consultation.patient
        if patient is None or patient.id in par_patient:
            continue
        par_patient[patient.id] = (patient, consultation)
    lignes = []
    for patient, consultation in par_patient.values():
        lignes.append({
            'nom': patient.nom or 'Non renseigné',
            'dossier': (consultation.numeFiche or str(consultation.id)),
            'identification': (patient.email or str(patient.id)),
            'sexe': patient.sexe_libelle or 'Non renseigné',
            'age': _age_texte(patient.date_nais) or 'Non renseigné',
            'groupe_sanguin': (patient.get_groupe_sanguin_display()
                               or 'Non renseigné'),
        })
    return lignes


def _recommandations(request):
    """Une ligne par FICHE, jamais fusionnée avec une autre."""
    _filtres, periode = _filtres_periode(request)
    fiches = (FicheAptitudePhysique.objects
              .filter(consultation__in=periode)
              .select_related('consultation', 'consultation__patient')
              .order_by('consultation__patient__nom',
                        'consultation__patient_id',
                        'consultation__created_at', 'id'))
    lignes = []
    for fiche in fiches:
        consultation = fiche.consultation
        patient = consultation.patient if consultation else None
        if patient is None:
            continue
        # Le parcours travail utilise son champ propre ; l'aptitude physique
        # conserve `recommandations`. Aucun texte générique n'est fabriqué.
        recommandation = (
            fiche.recommandations_professionnelles
            if fiche.parcours == 'TRAVAIL'
            else fiche.recommandations)
        lignes.append({
            'identification': (patient.email or str(patient.id)),
            'nom': patient.nom or 'Non renseigné',
            'sexe': patient.sexe_libelle or 'Non renseigné',
            'age': _age_texte(patient.date_nais) or 'Non renseigné',
            'recommandation': (recommandation or '').strip() or 'Non renseignée',
        })
    return lignes


def _generer_pdf(request, titre, mention, colonnes, largeurs, lignes):
    base = styles_de_base()
    normal = ParagraphStyle('ExportNormal', parent=base['Normal'],
                            fontName='Helvetica', fontSize=9, leading=12)
    petit = ParagraphStyle('ExportPetit', parent=base['Normal'],
                           fontName='Helvetica', fontSize=8, leading=10)
    centre = ParagraphStyle('ExportCentre', parent=base['Normal'],
                            fontName='Helvetica-Bold', fontSize=11,
                            leading=14, alignment=TA_CENTER)
    filtre = ParagraphStyle('ExportFiltre', parent=base['Normal'],
                            fontName='Helvetica', fontSize=8.5, leading=11,
                            textColor=THEME_GRAY)

    largeur = A4[0] - 3 * cm
    utilisateur = (request.user.get_full_name()
                   or getattr(request.user, 'username', '') or '')
    quand = timezone.localtime()
    story = [
        Paragraph('MÉDECINE DU TRAVAIL', centre),
        Paragraph('<u><b>%s</b></u>' % escape(titre.upper()),
                  base['TitreDocument']),
        Paragraph('Édité le %s à %s par %s'
                  % (quand.strftime('%d/%m/%Y'), quand.strftime('%H:%M'),
                     escape(utilisateur)), filtre),
    ]
    filtres = lire_filtres(request)
    for ligne in _resume_filtres(request.user, filtres):
        story.append(Paragraph('• ' + escape(ligne), filtre))
    story.append(Spacer(1, 8))

    entetes = [Paragraph('<b>%s</b>' % escape(libelle), petit)
               for libelle in colonnes]
    donnees = [entetes]
    for ligne in lignes:
        donnees.append([
            Paragraph(escape(str(ligne.get(cle) or '—')), petit)
            for cle in largeurs['cles']
        ])

    if not lignes:
        story.append(Paragraph('Aucun résultat pour ces filtres.', normal))
    else:
        tableau = Table(donnees,
                        colWidths=[largeur * ratio for ratio in largeurs['ratios']],
                        repeatRows=1)
        tableau.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), THEME_LIGHT),
            ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#B7C3D0')),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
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
        title=titre,
        author=utilisateur or 'Zola Médical',
    )

    def entete_pied(canvas, document):
        dessiner_entete_et_pied(canvas, document, succursale, logo=logo,
                                mention=mention)

    doc.build(story, onFirstPage=entete_pied, onLaterPages=entete_pied)
    pdf = buffer.getvalue()
    buffer.close()
    return pdf


def generer_rapport_identites_pdf(request):
    lignes = _identites(request)
    return _generer_pdf(
        request,
        'Rapport des identités des patients',
        'Rapport des identités — Aptitude physique',
        ['Nom complet', 'N° dossier', "N° d'identification", 'Sexe',
         'Âge', 'Groupe sanguin'],
        {'cles': ['nom', 'dossier', 'identification', 'sexe', 'age',
                  'groupe_sanguin'],
         'ratios': [0.24, 0.14, 0.18, 0.10, 0.13, 0.21]},
        lignes)


def generer_rapport_recommandations_pdf(request):
    lignes = _recommandations(request)
    return _generer_pdf(
        request,
        'Rapport des recommandations',
        'Rapport des recommandations — Aptitude physique',
        ["N° d'identification", 'Nom complet', 'Sexe', 'Âge',
         'Recommandation'],
        {'cles': ['identification', 'nom', 'sexe', 'age', 'recommandation'],
         'ratios': [0.20, 0.26, 0.10, 0.12, 0.32]},
        lignes)
