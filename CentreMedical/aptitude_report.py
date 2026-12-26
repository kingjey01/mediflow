# -*- coding: utf-8 -*-
"""RAPPORT IMPRIMABLE — FICHE DE CONSULTATION D'APTITUDE PHYSIQUE (tâche 119).

CE MODULE NE MODIFIE AUCUN MODÈLE. Il lit la fiche, la consultation, la venue,
les constantes et les examens déjà enregistrés, puis produit un PDF en trois
pages qui reprend la fiche papier fournie comme référence.

MÉCANISME : ReportLab, comme les autres rapports du projet. L'en-tête, le pied
de page et la palette viennent de `rapport_theme` / `report_logo` ; aucune
nouvelle bibliothèque, aucune coordonnée inventée.

Le document reprend les rubriques 1 à 6 du récapitulatif, sans section de
validation ni mention de confidentialité ajoutée.

LES CASES À COCHER sont rendues en `[X]` / `[ ]`. Une valeur vide reste
décochée : on ne coche jamais une case par défaut, et on ne confond pas
« non renseigné » avec « normal » ou « anormal ».
"""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (PageBreak, Paragraph, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

from parametrage.models import filtrer_par_societe

from .models import APTITUDES, EPI, Medecin, RisqueProfessionnel
from .rapport_theme import (THEME_GRAY, THEME_LIGHT, THEME_SECONDARY,
                            dessiner_entete_et_pied, marge_haute,
                            styles_de_base)
from .report_logo import logo_de


# Liste des examens telle qu'elle figure sur la fiche papier. Les clés servent
# à reconnaître un examen réellement demandé dont le libellé peut différer
# (« NFS », « NFS sanguine »…). Aucun examen n'est créé : on ne fait que lire.
EXAMENS_PAPIER = [
    ('NFS', ('nfs',)),
    ('Glycémie', ('glyc',)),
    ('ECG', ('ecg', 'électro', 'electro')),
    ('Audiométrie', ('audiom',)),
    ('Acuité visuelle', ('acuité', 'acuite', 'vision')),
    ('Urée / créa', ('urée', 'uree', 'créa', 'crea')),
    ('Radiographie', ('radio',)),
    ('Profil viral', ('viral',)),
    ('SGOT / SGPT', ('sgot', 'sgpt', 'transamin')),
    ('Profil lipidique', ('lipid',)),
    ('Groupe sanguin', ('groupe', 'sanguin')),
    ('Urines de routine', ('urine',)),
]

MOTIFS_PAPIER = [
    ('EMBAUCHE', 'Embauche'),
    ('PERIODIQUE', 'Périodique'),
    ('REPRISE', 'Reprise'),
    ('CHANGEMENT', 'Changement de poste'),
    ('DEMANDE', 'À la demande'),
    ('AUTRE', 'Autres'),
]


def _texte(valeur, defaut=''):
    """Valeur texte sûre, sans « None » imprimé."""
    if valeur is None:
        return defaut
    return str(valeur)


def _p(valeur, style):
    """Un paragraphe sûr : échappe le HTML et conserve les retours à la ligne."""
    texte = escape(_texte(valeur)).replace('\n', '<br/>')
    return Paragraph(texte or '&nbsp;', style)


def _case(coche):
    return '[X]' if coche else '[ ]'


def _grille(items, colonnes, largeur, styles):
    """Une grille de cases à cocher, sans ligne vide superflue."""
    cellules = [Paragraph('%s %s' % (_case(coche), escape(libelle)), styles['petit'])
                for libelle, coche in items]
    vides = (-len(cellules)) % colonnes
    cellules += [Paragraph('', styles['petit'])] * vides
    lignes = [cellules[i:i + colonnes] for i in range(0, len(cellules), colonnes)]
    if not lignes:
        return Paragraph('—', styles['petit'])
    table = Table(lignes, colWidths=[largeur / colonnes] * colonnes)
    table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 1),
        ('RIGHTPADDING', (0, 0), (-1, -1), 1),
        ('TOPPADDING', (0, 0), (-1, -1), 1),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 1),
    ]))
    return table


def _grille_libelles(libelles, colonnes, largeur, styles):
    """Grille de textes déjà composés (évaluations cliniques).

    `_grille` préfixe chaque cellule par une case ; ici les libellés portent
    EUX-MÊMES leurs cases (`[X] normal`, `[X] anormal`…), on ne les ajoute
    donc pas une seconde fois.
    """
    cellules = [Paragraph(escape(libelle), styles['petit']) for libelle in libelles]
    vides = (-len(cellules)) % colonnes
    cellules += [Paragraph('', styles['petit'])] * vides
    lignes = [cellules[i:i + colonnes] for i in range(0, len(cellules), colonnes)]
    if not lignes:
        return Paragraph('—', styles['petit'])
    table = Table(lignes, colWidths=[largeur / colonnes] * colonnes)
    table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 1),
        ('RIGHTPADDING', (0, 0), (-1, -1), 1),
        ('TOPPADDING', (0, 0), (-1, -1), 1),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 1),
    ]))
    return table


def _table_champs(lignes, largeur, styles):
    """Tableau libellé/valeur de la section 1."""
    data = [[Paragraph('<b>%s</b>' % escape(libelle), styles['petit']),
             _p(valeur, styles['petit'])]
            for libelle, valeur in lignes]
    table = Table(data, colWidths=[4.3 * cm, largeur - 4.3 * cm])
    table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 2),
        ('RIGHTPADDING', (0, 0), (-1, -1), 2),
        ('TOPPADDING', (0, 0), (-1, -1), 1.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 1.5),
        ('LINEBELOW', (0, 0), (-1, -1), 0.25, colors.HexColor('#D9D9D9')),
    ]))
    return table


def _motif_coche(motif, cle):
    if motif is None:
        return False
    code = (motif.code or '').upper()
    designation = (motif.designation or '').strip().upper()
    return cle.upper() in code or cle.upper() in designation


def _examen_present(examens, cles):
    for ligne in examens:
        nom = (ligne.get('nom_examen') or '').lower()
        if any(cle in nom for cle in cles):
            return True
    return False


def generer_fiche_aptitude_pdf(consultation, fiche, user):
    """Construit le PDF de la fiche d'aptitude et rend ses octets.

    `fiche` doit exister : une fiche non commencée n'a rien à imprimer.
    `user` sert au périmètre des référentiels (risques, EPI, antécédents).
    """
    # Imports LOCAUX : `views_aptitude` importe ce module à l'appel, et ces
    # helpers y vivent déjà. Les importer ici évite un cycle au chargement.
    from .views import _age_texte, _demandes_examen_consultation
    from .views_aptitude import (_champs_antecedents, _constantes_et_source,
                                 _defauts_professionnels, _imc,
                                 _options_antecedents, _passage_aptitude)

    patient = consultation.patient
    passage = _passage_aptitude(consultation)
    defauts = _defauts_professionnels(consultation)
    constantes, source_constantes = _constantes_et_source(consultation, passage)
    imc = _imc(constantes)
    champs = _champs_antecedents(user)
    options_antecedents = _options_antecedents(champs)
    risques_dispo = list(filtrer_par_societe(RisqueProfessionnel.objects, user)
                         .filter(actif=True).order_by('ordre', 'designation'))
    epi_dispo = list(filtrer_par_societe(EPI.objects, user)
                     .filter(actif=True).order_by('ordre', 'designation'))
    examens = (_demandes_examen_consultation(
        consultation, fiche_aptitude=fiche, avec_rapport=True)
        if fiche is not None else [])
    motif = passage.motif if passage else None

    # Identité : le numéro GÉNÉRÉ À LA CRÉATION du patient, et non sa clé
    # technique. Le numéro de dossier est celui de la consultation.
    numero_identification = ''
    if patient is not None:
        candidat = (patient.email or '').strip()
        if candidat and '@' not in candidat:
            numero_identification = candidat
    dossier = str(consultation.id)
    age = _age_texte(patient.date_nais if patient else None)
    # MÉDECIN RESPONSABLE DE LA CONSULTATION — jamais l'utilisateur qui imprime.
    # `medecin_du_jour` suit la règle métier du dernier passage portant un
    # médecin ; à défaut seulement, la fiche validée désigne son validateur.
    medecin_responsable = getattr(consultation, 'medecin_du_jour', None)
    if medecin_responsable is None and fiche is not None and fiche.valide_par_id:
        medecin_responsable = Medecin.objects.filter(
            user_id=fiche.valide_par_id).first()
    nom_medecin_responsable = (
        medecin_responsable.Nom if medecin_responsable is not None else '')
    if not nom_medecin_responsable and fiche is not None and fiche.valide_par:
        nom_medecin_responsable = fiche.valide_par.nom_affiche

    risque_ids = set(fiche.risques.values_list('id', flat=True)) if fiche else set()
    epi_ids = set(fiche.epi.values_list('id', flat=True)) if fiche else set()
    antecedent_libelles = ({(o.libelle or '').strip().lower()
                            for o in fiche.antecedents.all()}
                           if fiche else set())

    style_base = styles_de_base()
    styles = {
        'titre': style_base['TitreDocument'],
        'sous_titre': style_base['SousTitre'],
        'normal': ParagraphStyle('AptNormal', parent=style_base['Normal'],
                                 fontName='Helvetica', fontSize=9, leading=12),
        'petit': ParagraphStyle('AptPetit', parent=style_base['Normal'],
                                fontName='Helvetica', fontSize=8, leading=10),
        'centre': ParagraphStyle('AptCentre', parent=style_base['Normal'],
                                 fontName='Helvetica-Bold', fontSize=11,
                                 leading=14, alignment=TA_CENTER),
        'italique': ParagraphStyle('AptItalique', parent=style_base['Normal'],
                                   fontName='Helvetica-Oblique', fontSize=8.5,
                                   leading=11, alignment=TA_CENTER,
                                   textColor=THEME_GRAY),
        'section': ParagraphStyle('AptSection', parent=style_base['SousTitre'],
                                  fontSize=10.5, spaceBefore=8, spaceAfter=4),
        'encadre': ParagraphStyle('AptEncadre', parent=style_base['Normal'],
                                  fontName='Helvetica', fontSize=8.5, leading=11),
    }

    largeur = A4[0] - 3 * cm
    story = []

    # ------------------------------------------------------------------
    # EN-TÊTE DU DOCUMENT
    # ------------------------------------------------------------------
    story.append(Paragraph('MÉDECINE DU TRAVAIL', styles['centre']))
    story.append(Spacer(1, 4))
    # LES DEUX NUMÉROS SONT VERTICAUX : un par ligne, comme sur la fiche papier.
    # Les mettre côte à côte rendait la ligne trop longue et agglutinait deux
    # informations distinctes.
    story.append(Paragraph('<b>N° IDENTIFICATION PATIENT :</b> %s'
                           % escape(numero_identification or '................'),
                           styles['petit']))
    story.append(Paragraph('<b>N° DOSSIER MÉDICAL :</b> %s'
                           % escape(dossier or '................'),
                           styles['petit']))
    story.append(Spacer(1, 8))
    story.append(Paragraph("FICHE DE CONSULTATION D'APTITUDE", styles['titre']))
    story.append(Paragraph('DOCUMENT MÉDICAL CONFIDENTIEL — SECRET MÉDICAL',
                           styles['italique']))
    story.append(Spacer(1, 8))

    # ------------------------------------------------------------------
    # SECTION 1 — IDENTIFICATION DU TRAVAILLEUR
    # ------------------------------------------------------------------
    section1 = [Paragraph('1. IDENTIFICATION DU TRAVAILLEUR', styles['section'])]
    # Le rapport affiche la VALEUR renseignée, sans cases à cocher :
    # « Masculin » ou « Féminin » (ou « Non renseigné »).
    sexe_txt = (patient.sexe_libelle if patient else '').strip()
    date_consult = ''
    if passage is not None and passage.date_arrivee:
        date_consult = passage.date_arrivee.strftime('%d/%m/%Y')
    elif consultation.created_at:
        date_consult = consultation.created_at.strftime('%d/%m/%Y')
    section1.append(_table_champs([
        # LE DOSSIER NE CONTIENT QU'UN « NOM » COMPLET : pas de prénom séparé
        # à afficher. On ne crée donc pas une ligne « Prénom » vide.
        ('Nom et postnom', patient.nom if patient else ''),
        ('Numéro de téléphone', patient.telephone if patient else ''),
        ('Sexe', sexe_txt or 'Non renseigné'),
        ('Âge', age),
        ('Groupe sanguin', (patient.get_groupe_sanguin_display()
                            if patient else '') or 'Non renseigné'),
        ('Médecin ayant réalisé la consultation',
         nom_medecin_responsable or 'Non renseigné'),
        ('Employeur', fiche.employeur or defauts.get('employeur') or ''),
        ('Service / Département', fiche.departement or defauts.get('departement') or ''),
        ('Poste / Fonction', fiche.poste or defauts.get('poste') or ''),
    ], largeur, styles))
    story.extend(section1)

    # Motif : la désignation réellement enregistrée, comme dans le
    # récapitulatif. Pas de grille de toutes les cases papier.
    motif_texte = (motif.designation if motif else '') or ''
    precision = (passage.motif_precision if passage else '') or ''
    if precision:
        motif_texte += ' (%s)' % precision
    story.append(Paragraph('<b>Motif :</b> %s' % escape(motif_texte or '—'),
                           styles['petit']))

    # ------------------------------------------------------------------
    # SECTION 2 — POSTE, TÂCHES ET RISQUES
    # ------------------------------------------------------------------
    story.append(Paragraph('2. POSTE — TÂCHES ET RISQUES PROFESSIONNELS',
                           styles['section']))
    story.append(Paragraph('<b>Tâches principales :</b>', styles['petit']))
    story.append(_p(fiche.taches_principales, styles['petit']))
    risques_selectionnes = [r.designation for r in risques_dispo
                            if r.id in risque_ids]
    epi_selectionnes = [e.designation for e in epi_dispo if e.id in epi_ids]
    story.append(Paragraph('<b>Risques professionnels :</b> %s'
                           % escape(', '.join(risques_selectionnes) or '—'),
                           styles['petit']))
    story.append(Paragraph('<b>Autres risques / contraintes :</b>', styles['petit']))
    story.append(_p(fiche.autres_risques, styles['petit']))
    story.append(Paragraph('<b>EPI :</b> %s'
                           % escape(', '.join(epi_selectionnes) or '—'),
                           styles['petit']))
    story.append(Paragraph('<b>Autres équipements :</b>', styles['petit']))
    story.append(_p(fiche.autres_epi, styles['petit']))

    # ------------------------------------------------------------------
    # SECTION 3 — ANTÉCÉDENTS ET DONNÉES MÉDICALES
    # ------------------------------------------------------------------
    story.append(Paragraph('3. ANTÉCÉDENTS ET DONNÉES MÉDICALES', styles['section']))
    antecedent_selectionnes = [o.libelle for o in fiche.antecedents.all()
                               if (o.libelle or '').strip()]
    story.append(Paragraph('<b>Antécédents confirmés :</b> %s'
                           % escape(', '.join(antecedent_selectionnes) or '—'),
                           styles['petit']))
    story.append(Paragraph('<b>Antécédents / précisions :</b>', styles['petit']))
    story.append(_p(fiche.antecedents_precisions, styles['petit']))
    story.append(Paragraph('<b>Traitements en cours :</b>', styles['petit']))
    story.append(_p(fiche.traitements_en_cours, styles['petit']))
    story.append(Paragraph('<b>Antécédents professionnels pertinents :</b>', styles['petit']))
    story.append(_p(fiche.antecedents_professionnels, styles['petit']))

    # ------------------------------------------------------------------
    # SECTION 4 — EXAMEN CLINIQUE
    # ------------------------------------------------------------------
    story.append(Paragraph('4. EXAMEN CLINIQUE', styles['section']))
    # « SpO2 » en ASCII : Helvetica n'a pas le glyphe subscript « ₂ », qui
    # s'imprimait comme un carré vide.
    entetes = ['Poids', 'Taille', 'IMC', 'TA', 'Pouls', 'SpO2', 'FR', 'Temp.']
    valeurs = [
        _texte(constantes.get('poids')), _texte(constantes.get('taille')),
        _texte(imc), _texte(constantes.get('tention')),
        _texte(constantes.get('pouls')), _texte(constantes.get('saturation')),
        _texte(constantes.get('frequence_respiratoire')),
        _texte(constantes.get('temperature')),
    ]
    tableau_vitaux = Table([entetes, valeurs], colWidths=[largeur / 8] * 8)
    tableau_vitaux.setStyle(TableStyle([
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 8),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('BACKGROUND', (0, 0), (-1, 0), THEME_LIGHT),
        ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#C9D3DF')),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
    ]))
    story.append(tableau_vitaux)
    story.append(Spacer(1, 4))

    def evaluation(libelle, valeur):
        if valeur is True:
            return '%s %s normal' % (_case(True), libelle)
        if valeur is False:
            return '%s %s normal    %s anormal' % (_case(False), libelle, _case(True))
        return '%s %s normal    %s anormal' % (_case(False), libelle, _case(False))

    evaluations = [
        ('État général', fiche.etat_general_normal),
        ('Cardio', fiche.cardiovasculaire_normal),
        ('Respiratoire', fiche.respiratoire_normal),
        ('Locomoteur', fiche.locomoteur_normal),
        ('Neurologique', fiche.neurologique_normal),
        ('ORL / audition', fiche.orl_audition_normal),
    ]
    story.append(_grille_libelles([evaluation(l, v) for l, v in evaluations],
                                  2, largeur, styles))
    story.append(Paragraph('<b>Vision OD / OG :</b> %s / %s'
                           % (escape(_texte(fiche.vision_od, '—')),
                              escape(_texte(fiche.vision_og, '—'))), styles['petit']))
    story.append(Paragraph('<b>Observations cliniques :</b>', styles['petit']))
    story.append(_p(fiche.observations_cliniques, styles['petit']))

    # ------------------------------------------------------------------
    # SECTION 5 — EXAMENS COMPLÉMENTAIRES
    # ------------------------------------------------------------------
    story.append(Paragraph('5. EXAMENS COMPLÉMENTAIRES', styles['section']))
    if examens:
        lignes = [[Paragraph('<b>%s</b>' % titre, styles['petit'])
                   for titre in ('Examen', 'Type / catégorie', 'Résultat',
                                 'Référence', 'Interprétation',
                                 'Observations')]]
        for e in examens:
            type_txt = (e.get('type_libelle')
                        or e.get('type_categorie')
                        or e.get('famille') or '')
            observation = (e.get('rapport_observations')
                           or e.get('comment') or e.get('but') or '')
            lignes.append([
                _p(e.get('nom_examen'), styles['petit']),
                _p(type_txt, styles['petit']),
                _p(e.get('resultat'), styles['petit']),
                # `Examens.val_normal` est la seule référence enregistrée.
                # Aucune unité structurée n'existe : on n'en invente pas.
                _p(e.get('val_normal'), styles['petit']),
                _p(e.get('interpretation'), styles['petit']),
                _p(observation, styles['petit']),
            ])
        t = Table(lignes, colWidths=[largeur * 0.20, largeur * 0.14,
                                     largeur * 0.16, largeur * 0.14,
                                     largeur * 0.18, largeur * 0.18],
                  repeatRows=1)
        t.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('BACKGROUND', (0, 0), (-1, 0), THEME_LIGHT),
            ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#C9D3DF')),
            ('FONTSIZE', (0, 0), (-1, -1), 8),
            ('TOPPADDING', (0, 0), (-1, -1), 3),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ]))
        story.append(t)
    else:
        story.append(Paragraph('Aucun examen complémentaire demandé.', styles['petit']))
    story.append(Paragraph('<b>Résultats / interprétation :</b>', styles['petit']))
    story.append(_p(fiche.resultats_interpretation, styles['petit']))

    # ------------------------------------------------------------------
    # SECTION 6 — SYNTHÈSE ET APTITUDE
    # ------------------------------------------------------------------
    story.append(Paragraph('6. SYNTHÈSE ET APTITUDE', styles['section']))
    for libelle, valeur in (
            ('Éléments médicaux pertinents', fiche.elements_medicaux),
            ('Compatibilité avec les exigences du poste', fiche.compatibilite_poste),
            # Le texte libre et les quatre choix sont DEUX informations
            # distinctes : les libeller séparément évite deux titres identiques.
            ('Conclusion médicale (précisions)', fiche.conclusion_medicale)):
        story.append(Paragraph('<b>%s :</b>' % escape(libelle), styles['petit']))
        story.append(_p(valeur, styles['petit']))
    story.append(Paragraph('<b>CONCLUSION MÉDICALE</b>', styles['petit']))
    story.append(_grille([(libelle, fiche.aptitude == code)
                          for code, libelle in APTITUDES], 2, largeur, styles))
    story.append(Paragraph('<b>Restrictions / aménagements éventuels :</b>', styles['petit']))
    story.append(_p(fiche.restrictions, styles['petit']))
    story.append(Paragraph('<b>Recommandations / suivi :</b>', styles['petit']))
    story.append(_p(fiche.recommandations, styles['petit']))
    reevaluation = (fiche.date_reevaluation.strftime('%d/%m/%Y')
                    if fiche.date_reevaluation else '')
    story.append(Paragraph('<b>Date de réévaluation, si nécessaire :</b> %s'
                           % escape(reevaluation or '—'), styles['petit']))

    # ------------------------------------------------------------------
    # BUILD
    # ------------------------------------------------------------------
    succursale = consultation.sirccussal or (patient.sirccussal if patient else None)
    logo = logo_de(succursale)

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        leftMargin=1.5 * cm, rightMargin=1.5 * cm,
        # 3,4 cm comme les autres rapports : le pied de page légal peut
        # désormais compter quatre lignes (adresse, identifiants, téléphone,
        # courriel) plus la mention de page.
        topMargin=marge_haute(), bottomMargin=3.4 * cm,
        # Pas de compression : le texte reste lisible par les outils d'extraction
        # (contrôle du rapport), et le document ne contient aucune image lourde.
        pageCompression=0,
        title="Fiche de consultation d'aptitude — consultation %s" % consultation.id,
        author=nom_medecin_responsable or 'Zola Médical',
    )

    def entete_pied(canvas, doc):
        dessiner_entete_et_pied(canvas, doc, succursale, logo=logo,
                                mention="Fiche de consultation d'aptitude")

    doc.build(story, onFirstPage=entete_pied, onLaterPages=entete_pied)
    pdf = buffer.getvalue()
    buffer.close()
    return pdf
