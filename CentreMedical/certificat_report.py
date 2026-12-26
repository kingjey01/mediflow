# -*- coding: utf-8 -*-
"""CERTIFICAT D'APTITUDE MÉDICALE AU POSTE (tâche 121).

Réutilise ReportLab et les helpers de `rapport_theme` / `report_logo`, comme la
fiche d'aptitude. Le certificat est un document d'UNE PAGE.

DEUX ENTRÉES :
  * `construire_donnees_certificat(...)` — rassemble les données à imprimer,
    à partir de la fiche validée ;
  * `generer_certificat_pdf(donnees, succursale)` — imprime CES données.

POUR UN CERTIFICAT DÉLIVRÉ, on lui passe l'instantané JSON enregistré en base :
le document reste identique même si la fiche, le patient ou le médecin changent
ensuite. Pour une prévisualisation, on construit les mêmes données depuis la
fiche vivante.

TEXTE MÉDICAL : les formulations d'inaptitude temporaire et d'inaptitude sont
des structures provisoires, à faire valider médicalement avant production. Les
formulations « apte » reprennent le document de référence.
"""
import json
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import (Image, Paragraph, SimpleDocTemplate, Spacer,
                                Table, TableStyle)

from .accords_certificat import AccordsCertificat
from .models import APTITUDES
from .rapport_theme import THEME_LIGHT, dessiner_entete, marge_haute, styles_de_base
from .report_logo import (chemin_stocke, dessiner_pied_de_page, flux_image,
                          identite_pied_de_page, lignes_pied_legal, logo_de,
                          nom_image)


LIEU_DELIVRANCE = 'Kinshasa'

TEXTE_FINAL = (
    "Le présent certificat est établi après examen médical et est délivré à la "
    "demande de %s / de l'employeur, pour servir et valoir ce que de droit. Il "
    "ne préjuge pas des conditions particulières d'exercice du poste qui "
    "doivent être appréciées au regard des risques professionnels identifiés."
)


def _texte_final(accords):
    """Le texte de délivrance, accordé au PATIENT.

    Seul « l'intéressé » s'accorde : « le présent certificat est établi » et
    « est délivré » restent au masculin, car ils désignent le CERTIFICAT.
    """
    return TEXTE_FINAL % accords.interessee


def categorie_reference(patient):
    """Le jeton de CATÉGORIE utilisé dans la référence `XXX/CATEGORIE/AAAA/NNN`.

    Source : `Patient.categorie_malade.designation`, avec repli sur le contrat
    de la catégorie, puis « GEN ». Le libellé est réduit aux lettres/chiffres
    pour que la référence reste lisible et sans séparateur ambigu.
    """
    categorie = getattr(patient, 'categorie_malade', None) if patient else None
    # LA CATÉGORIE EST REPRISE TELLE QU'ELLE EST EN BASE : casse et libellé
    # conservés (« miltext », « immo », « MILTEX »…). On ne la normalise pas.
    # Seul « / » est remplacé par « - » pour ne pas casser les quatre segments
    # de la référence. `GEN` n'est utilisé QUE si aucune catégorie n'existe.
    texte = (getattr(categorie, 'designation', '') or '').strip()
    if not texte:
        contrat = getattr(categorie, 'contrat', None)
        texte = ((getattr(contrat, 'designation', '') or '')
                 or (getattr(contrat, 'code', '') or '')).strip()
    return texte.replace('/', '-')[:20] if texte else 'GEN'


def _medecin_du_certificat(consultation, fiche):
    """Le praticien qui a réalisé et validé la consultation.

    `fiche.valide_par` est un COMPTE : on retrouve sa fiche `Medecin`. À défaut,
    le médecin de référence de l'épisode — jamais le compte connecté par
    défaut, qui peut être un administratif.
    """
    from .models import Medecin
    if fiche is not None and fiche.valide_par_id:
        fiche_medecin = Medecin.objects.filter(user_id=fiche.valide_par_id).first()
        if fiche_medecin is not None:
            return fiche_medecin
    return consultation.medecin_du_jour


def _conclusion_html(aptitude, restrictions, accords):
    """La conclusion médicale, avec la décision EN GRAS.

    Les formulations « apte » suivent le document de référence. Les deux
    formulations d'inaptitude sont des STRUCTURES PROVISOIRES : elles ne
    contiennent ni durée ni date de reprise inventées, et doivent être validées
    médicalement avant production.

    LE SUJET ET LE PARTICIPE s'accordent au sexe du PATIENT (`accords`) ; la
    décision médicale, elle, n'est jamais modifiée.
    """
    restrictions = (restrictions or '').strip()
    if aptitude == 'APTE':
        return ("À l'issue de l'examen médical, l'aptitude est à consigner selon "
                "les constatations cliniques et paracliniques : %s, sans "
                "contre-indication médicale relevée à ce jour, sous réserve du "
                "respect des exigences et conditions de travail liées au poste "
                "occupé." % accords.phrase_decision(
                    "APTE À L'EXERCICE DE SES FONCTIONS PROFESSIONNELLES"))
    if aptitude == 'APTE_RESTRICTIONS':
        suite = ((" Les restrictions enregistrées sont les suivantes : %s."
                  % escape(restrictions)) if restrictions else '')
        return ("À l'issue de l'examen médical, l'aptitude est à consigner selon "
                "les constatations cliniques et paracliniques : %s.%s" % (
                    accords.phrase_decision(
                        "APTE À L'EXERCICE DE SES FONCTIONS PROFESSIONNELLES, "
                        "AVEC LES RESTRICTIONS SUIVANTES"), suite))
    if aptitude == 'INAPTE_TEMPORAIRE':
        # FORMULATION PROVISOIRE — À VALIDER. Aucune durée, aucune date de
        # reprise : on n'invente pas de donnée médicale.
        return ("À l'issue de l'examen médical, %s." % accords.phrase_decision(
            "INAPTE TEMPORAIREMENT À L'EXERCICE DE SES FONCTIONS "
            "PROFESSIONNELLES"))
    if aptitude == 'INAPTE':
        # FORMULATION PROVISOIRE — À VALIDER.
        return ("À l'issue de l'examen médical, %s." % accords.phrase_decision(
            "INAPTE À L'EXERCICE DE SES FONCTIONS PROFESSIONNELLES"))
    return ("Aucune conclusion d'aptitude n'est enregistrée : le certificat ne "
            "peut pas être délivré.")


def _observations(fiche):
    """Observations / restrictions du certificat.

    ON NE DÉDUIT PAS « AUCUNE RESTRICTION » D'UNE FICHE NON VALIDÉE : dans ce
    cas, le texte le dit explicitement. Une fiche validée sans restriction
    affiche la phrase du document de référence.
    """
    restrictions = (fiche.restrictions or '').strip()
    if not fiche.date_validation:
        return "Fiche non validée : les restrictions ne sont pas définitives."
    if restrictions:
        return restrictions
    return "Aucune restriction médicale particulière."


def construire_donnees_certificat(consultation, fiche, reference,
                                  date_delivrance, medecin=None, preview=False):
    """Les données imprimées du certificat, sous forme sérialisable en JSON.

    Aucun objet modèle n'est conservé dans le dictionnaire : il doit pouvoir
    être stocké tel quel dans `CertificatAptitude.contenu`.
    """
    patient = consultation.patient
    medecin = medecin or _medecin_du_certificat(consultation, fiche)
    # LES ACCORDS SONT CALCULÉS UNE FOIS : le patient et le signataire ont
    # chacun leur genre, et le rapport ne contient aucun test de sexe.
    accords = AccordsCertificat.depuis(patient, medecin)
    nom_medecin = ((medecin.Nom or '') if medecin is not None else '') or ''
    qualification = ((medecin.specialite_affichee or '')
                     if medecin is not None else '') or 'Médecin'
    numero = ((medecin.numero_ordre or '') if medecin is not None else '') or ''
    restrictions = (fiche.restrictions or '').strip()
    aptitude = fiche.aptitude or ''
    libelle_aptitude = dict(APTITUDES).get(aptitude, aptitude)
    date_txt = date_delivrance.strftime('%d/%m/%Y') if date_delivrance else ''

    # LIEU ET PIED LÉGAL : LUS DANS LA SOCIÉTÉ (base de données). Le lieu du
    # document de référence (« Kinshasa ») n'est qu'un repli si la société n'a
    # pas de ville enregistrée. Le pied est figé dans l'instantané.
    societe = (getattr(consultation.sirccussal, 'societe', None)
               if consultation.sirccussal_id else None)
    ville = ((getattr(societe, 'ville', '') or '').strip()
             or LIEU_DELIVRANCE)
    # MÊME PIED QUE TOUS LES RAPPORTS : coordonnées légales de la société,
    # avec repli sur l'ancien pied (succursale + société) si elle est vide.
    pied_lignes = (lignes_pied_legal(consultation.sirccussal)
                   or identite_pied_de_page(consultation.sirccussal))
    # LOGO, CACHET ET SIGNATURE (tâche 124) : on fige leur NOM STOCKÉ dans
    # l'instantané. Une nouvelle image téléversée ensuite reçoit un nom neuf
    # (Django ne remplace jamais un fichier existant) : le certificat déjà
    # délivré continue donc d'imprimer les images de sa délivrance, et non
    # celles du dossier d'aujourd'hui.
    logo_image = nom_image(getattr(societe, 'logo', None))
    cachet_image = nom_image(getattr(societe, 'cachet', None))
    signature_image = nom_image(getattr(medecin, 'signature', None))

    # « soussigné » suit le MÉDECIN, « agent / désigné » suit le PATIENT :
    # deux accords indépendants dans la MÊME phrase.
    identite_medecin = ', '.join(
        element for element in (nom_medecin, qualification) if element)
    intro = ("Je %s, %s, certifie avoir procédé à l'examen médical de %s "
             "ci-dessous, dans le cadre de l'évaluation de son aptitude à "
             "l'exercice de ses fonctions professionnelles."
             % (accords.soussigne, identite_medecin, accords.agent_designee))

    return {
        'reference': reference,
        'date_delivrance': date_txt,
        'lieu': ville,
        'pied_lignes': pied_lignes,
        'logo_image': logo_image,
        'cachet_image': cachet_image,
        'signature_image': signature_image,
        'preview': bool(preview),
        'patient_nom': (patient.nom or '') if patient else '',
        'patient_date_nais': (patient.date_nais or '') if patient else '',
        'patient_sexe': (patient.get_sexe_display() or '') if patient else '',
        'medecin_nom': nom_medecin,
        'medecin_qualification': qualification,
        'medecin_numero': numero,
        'intro': intro,
        'conclusion_html': _conclusion_html(aptitude, restrictions, accords),
        'observations': _observations(fiche),
        'texte_final': _texte_final(accords),
        'aptitude': aptitude,
        'aptitude_libelle': libelle_aptitude,
    }


def donnees_depuis_json(contenu):
    """Relit l'instantané d'un certificat délivré."""
    return json.loads(contenu)


def _dessiner_pied_legal(canvas, lignes, largeur, bas=0.9 * cm):
    """Pied de page légal du certificat, centré, sur les données de la société.

    Les lignes sont celles de l'instantané pour un certificat délivré : elles
    ne changent donc pas si la fiche société est modifiée plus tard.
    """
    lignes = [ligne for ligne in (lignes or []) if (ligne or '').strip()]
    if not lignes:
        return False
    canvas.saveState()
    pas = 9.4
    y = bas + (len(lignes) - 1) * pas
    for i, ligne in enumerate(lignes):
        taille = 7.5
        while (taille > 6
               and stringWidth(ligne, 'Helvetica', taille) > largeur - 2 * cm):
            taille -= 0.3
        canvas.setFillColor(colors.HexColor('#4A6FA5' if i == 0 else '#6C757D'))
        canvas.setFont('Helvetica', taille)
        canvas.drawCentredString(largeur / 2.0, y, ligne)
        y -= pas
    canvas.restoreState()
    return True


def _image_flowable(nom, largeur_max, hauteur_max):
    """Une image de l'instantané, dimensionnée SANS DÉFORMATION, ou `None`.

    `preserveAspectRatio` est reproduit ici : on calcule le facteur le plus
    contraignant des deux, puis on fixe la taille réellement dessinée. Une
    signature large et basse et un cachet carré tiennent donc chacun dans leur
    case sans jamais être étirés.

    Un nom absent, un fichier disparu, une image illisible : `None`, et le
    certificat s'imprime sans cette image — une décoration ne fait jamais
    échouer un document médical.
    """
    flux = flux_image(nom)
    if flux is None:
        return None
    try:
        from reportlab.lib.utils import ImageReader
        lecteur = ImageReader(flux)
        largeur, hauteur = lecteur.getSize()
        flux.seek(0)
        if not largeur or not hauteur:
            return None
        echelle = min(largeur_max / float(largeur),
                      hauteur_max / float(hauteur))
        return Image(flux, width=largeur * echelle, height=hauteur * echelle)
    except Exception:
        return None


def generer_certificat_pdf(donnees, succursale=None):
    """Imprime le certificat à partir des DONNÉES (jamais de la fiche vivante)."""
    styles = styles_de_base()
    normal = ParagraphStyle('CertNormal', parent=styles['Normal'],
                            fontName='Helvetica', fontSize=9.5, leading=12.5)
    petit = ParagraphStyle('CertPetit', parent=normal, fontSize=9, leading=11.5)
    titre = ParagraphStyle('CertTitre', parent=styles['TitreDocument'],
                           fontSize=13.5, leading=17, spaceAfter=8)
    droite = ParagraphStyle('CertDroite', parent=normal, alignment=TA_RIGHT)
    droite_petit = ParagraphStyle('CertDroitePetit', parent=petit, alignment=TA_RIGHT)
    centre = ParagraphStyle('CertCentre', parent=normal, alignment=TA_CENTER)
    entete_med = ParagraphStyle('CertEnteteMed', parent=normal,
                                fontName='Helvetica-Bold', fontSize=11,
                                alignment=TA_CENTER)
    preview_style = ParagraphStyle('CertPreview', parent=petit,
                                   fontName='Helvetica-Bold', fontSize=8.5,
                                   textColor=colors.HexColor('#B8860B'),
                                   alignment=TA_CENTER)
    largeur = A4[0] - 4.4 * cm

    story = []
    story.append(Paragraph('MÉDECINE DU TRAVAIL', entete_med))
    story.append(Spacer(1, 10))
    story.append(Paragraph("<u><b>CERTIFICAT D'APTITUDE MÉDICALE AU POSTE</b></u>",
                           titre))
    story.append(Paragraph('Réf. certificat: <b>%s</b>'
                           % escape(donnees.get('reference') or ''), droite))
    if donnees.get('preview'):
        story.append(Paragraph('PRÉVISUALISATION — DOCUMENT NON DÉLIVRÉ',
                               preview_style))
    story.append(Spacer(1, 10))
    story.append(Paragraph(escape(donnees.get('intro') or ''), normal))
    story.append(Spacer(1, 14))

    # --- Tableau d'identité : trois informations SEULEMENT ---------------
    identite = [
        [Paragraph('<b>IDENTITÉ</b>', petit),
         Paragraph('<b>INFORMATIONS</b>', petit)],
        [Paragraph('Nom et postnom', petit),
         Paragraph(escape(donnees.get('patient_nom') or '—'), petit)],
        [Paragraph('Date de naissance', petit),
         Paragraph(escape(donnees.get('patient_date_nais') or '—'), petit)],
        [Paragraph('Sexe', petit),
         Paragraph(escape(donnees.get('patient_sexe') or '—'), petit)],
    ]
    tableau = Table(identite, colWidths=[largeur * 0.35, largeur * 0.65])
    tableau.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), THEME_LIGHT),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#B7C3D0')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING', (0, 0), (-1, -1), 3),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
    ]))
    story.append(tableau)
    story.append(Spacer(1, 18))

    # --- Conclusion : la phrase d'aptitude est déjà en <b> ----------------
    story.append(Paragraph('<b>Conclusion médicale:</b> '
                           + (donnees.get('conclusion_html') or ''), normal))
    story.append(Spacer(1, 14))
    story.append(Paragraph('<b>Observations / restrictions éventuelles:</b> '
                           + escape(donnees.get('observations') or ''), normal))
    story.append(Spacer(1, 14))
    story.append(Paragraph(escape(donnees.get('texte_final') or ''), normal))
    story.append(Spacer(1, 18))

    story.append(Paragraph('Fait à %s, le %s'
                           % (escape(donnees.get('lieu') or ''),
                              escape(donnees.get('date_delivrance') or '')), droite))
    story.append(Spacer(1, 14))
    signataire = '<b>%s</b>' % escape(donnees.get('medecin_nom') or '')
    if donnees.get('medecin_qualification'):
        signataire += '<br/>' + escape(donnees.get('medecin_qualification'))
    if donnees.get('medecin_numero'):
        signataire += ' - CNOM n° ' + escape(donnees.get('medecin_numero'))
    story.append(Paragraph(signataire, droite))

    # ZONE DE VALIDATION (tâche 132, §3) : le CACHET de la société au CENTRE
    # de la page, la SIGNATURE du praticien à DROITE, sur la MÊME ligne.
    #
    # LES COLONNES EXTÉRIEURES SONT DE LARGEUR ÉGALE : le centre de la colonne
    # médiane tombe donc exactement sur le centre de la page, quelle que soit la
    # largeur de la signature. Les deux images sont agrandies mais gardent leurs
    # proportions (`_image_flowable`) : aucun étirement, et la largeur des
    # colonnes empêche tout chevauchement.
    cachet = _image_flowable(donnees.get('cachet_image'), 4.6 * cm, 4.6 * cm)
    signature = _image_flowable(donnees.get('signature_image'), 5.6 * cm,
                                2.8 * cm)
    if cachet is not None or signature is not None:
        story.append(Spacer(1, 8))
        cote = 5.8 * cm
        zone_validation = Table(
            [['',
              cachet if cachet is not None else '',
              signature if signature is not None else '']],
            colWidths=[cote, largeur - 2 * cote, cote])
        zone_validation.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'BOTTOM'),
            ('ALIGN', (1, 0), (1, 0), 'CENTER'),
            ('ALIGN', (2, 0), (2, 0), 'RIGHT'),
            ('LEFTPADDING', (0, 0), (-1, -1), 0),
            ('RIGHTPADDING', (0, 0), (-1, -1), 0),
            ('TOPPADDING', (0, 0), (-1, -1), 0),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ]))
        story.append(zone_validation)
    story.append(Spacer(1, 24))
    story.append(Paragraph('<b>DOCUMENT MÉDICAL — CONFIDENTIEL</b>', centre))

    # LOGO DE L'INSTANTANÉ : un certificat délivré garde le logo de sa
    # délivrance. Les instantanés antérieurs à la tâche 124 n'ont pas la clé et
    # conservent le comportement d'origine (logo vivant de la succursale).
    if 'logo_image' in donnees:
        logo = chemin_stocke(donnees.get('logo_image'))
    else:
        logo = logo_de(succursale)
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        leftMargin=2.2 * cm, rightMargin=2.2 * cm,
        topMargin=marge_haute(), bottomMargin=2.2 * cm,
        pageCompression=0,
        title="Certificat d'aptitude — %s" % (donnees.get('reference') or ''),
        author=donnees.get('medecin_nom') or 'Zola Médical',
    )

    def entete_pied(canvas, document):
        largeur_page, hauteur = document.pagesize
        dessiner_entete(canvas, largeur_page, hauteur, logo=logo)
        # PIED LÉGAL : coordonnées de la société (RCCM, Id. Nat, NIF,
        # téléphone, courriel), telles qu'enregistrées. Repli sur le pied
        # standard du projet si la société n'a aucune coordonnée.
        if not _dessiner_pied_legal(canvas, donnees.get('pied_lignes'),
                                    largeur_page):
            # PAS DE CACHET ICI : il est déjà posé dans la zone de validation,
            # à côté de la signature. Deux cachets sur un même certificat
            # feraient douter de son authenticité.
            dessiner_pied_de_page(canvas, succursale, largeur_page, page=None,
                                  mention=None, avec_cachet=False)

    doc.build(story, onFirstPage=entete_pied, onLaterPages=entete_pied)
    pdf = buffer.getvalue()
    buffer.close()
    return pdf
