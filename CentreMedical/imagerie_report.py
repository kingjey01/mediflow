# -*- coding: utf-8 -*-
"""RAPPORT INSTITUTIONNEL D'IMAGERIE (tâches 152 et 153).

Le rapport est construit à partir du `ResultatPatient` déjà enregistré. Il ne
modifie aucune donnée et n'invente ni logo ni signature : le logo vient de la
société de la demande, la signature de la fiche du spécialiste affecté.

MISE EN PAGE (tâche 153) : elle reproduit le modèle institutionnel fourni, et
non une présentation « inspirée » de celui-ci :

  * logo de la société en haut à gauche, puis un filet bleu pleine largeur ;
  * nom du patient en gras, date du rapport à droite sur la même ligne ;
  * âge et sexe, clinique, examen demandé, médecin demandeur ;
  * nom de l'examen en majuscules, gras, souligné et centré ;
  * compte rendu, retours à la ligne du spécialiste préservés ;
  * « Conclusion : » en gras, puis le contenu de la conclusion ;
  * spécialiste, spécialité et CNOM en bas à droite, avec sa signature ;
  * filet orange et coordonnées administratives en pied de page.

Les primitives de logo, de signature et de coordonnées viennent de
`report_logo` — exactement celles qu'utilisent les certificats d'aptitude.
"""
import os
import re
import tempfile
from io import BytesIO
from xml.sax.saxutils import escape

from django.core.files.base import ContentFile
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import (Image, Paragraph, SimpleDocTemplate, Spacer,
                                Table, TableStyle)

from .report_logo import (dessiner_logo, identite_pied_de_page,
                          lignes_pied_legal, logo_de, signature_de)
from .views import _age_texte

# GÉOMÉTRIE DU MODÈLE (A4, 595 × 842 points). Les valeurs sont mesurées sur le
# PDF de référence : marge latérale d'environ 2,4 cm, filet bleu à 81 points du
# haut, filet orange à 119 points du bas.
MARGE = 2.4 * cm
HAUT_LIGNE_BLEUE = 81          # depuis le haut de la page
HAUT_LIGNE_ORANGE = 119        # depuis le bas de la page
HAUTEUR_ENTETE = 96            # réserve du bandeau, depuis le haut
# La réserve était de 112 points : le bloc d'identité commençait 31 points
# sous le filet bleu, alors que le logo s'arrête bien au-dessus. Réduire cette
# seule réserve rapproche l'identité du patient sans déplacer le logo, le filet
# ni aucun champ du bloc.
HAUTEUR_PIED = 135             # réserve du pied de page, depuis le bas

BLEU_FILE = colors.HexColor('#2B6FA8')
ORANGE_FILE = colors.HexColor('#E87722')
GRIS = colors.HexColor('#6C757D')

MOIS_FR = ('Janvier', 'Février', 'Mars', 'Avril', 'Mai', 'Juin', 'Juillet',
           'Août', 'Septembre', 'Octobre', 'Novembre', 'Décembre')


def _specialiste(resultat):
    demande = resultat.examEffect
    return demande.specialiste if demande else None


def _demandeur(resultat):
    demande = resultat.examEffect
    if demande is None:
        return ''
    if demande.consultation and demande.consultation.medecin:
        return demande.consultation.medecin.Nom or ''
    if demande.user:
        return (demande.user.get_full_name()
                or getattr(demande.user, 'nom_affiche', '')
                or demande.user.username)
    return ''


def _date_longue(valeur):
    """« 08 Octobre 2026 », comme le modèle. Chaîne vide si la date manque."""
    if not valeur:
        return ''
    try:
        valeur = timezone.localtime(valeur)
    except Exception:
        pass
    return '%02d %s %d' % (valeur.day, MOIS_FR[valeur.month - 1], valeur.year)


def _date_du_rapport(resultat):
    """La date imprimée à droite du nom du patient.

    C'est la date de VALIDATION du résultat : elle ne bouge pas lorsqu'un
    rapport déjà validé est réimprimé, et elle correspond à l'instant où le
    document a été établi. À défaut, l'instant présent.
    """
    demande = resultat.examEffect
    valeur = getattr(demande, 'date_validation', None) or timezone.now()
    return _date_longue(valeur)


def _ligne_date(resultat, succursale):
    """« Kinshasa, le 08 Octobre 2026 » — la ville vient de la société."""
    date = _date_du_rapport(resultat)
    if not date:
        return ''
    societe = getattr(succursale, 'societe', None)
    ville = (getattr(societe, 'ville', '') or '').strip()
    return '%s, le %s' % (ville, date) if ville else 'le %s' % date


def _html(valeur, defaut='—'):
    """Échappe un texte et CONSERVE ses retours à la ligne et son indentation.

    Le modèle impose de ne pas fusionner les paragraphes du spécialiste. Un
    `Paragraph` ReportLab ignore un saut de ligne : on le traduit donc en
    `<br/>`. Les espaces de tête sont converties en `&nbsp;` pour que
    l'indentation volontairement saisie survive, elle aussi.
    """
    texte = '' if valeur is None else str(valeur).replace('\r\n', '\n')
    if not texte.strip():
        return defaut
    texte = escape(texte)
    lignes = []
    for ligne in texte.split('\n'):
        marge = re.match(r' +', ligne)
        if marge:
            ligne = '&nbsp;' * len(marge.group(0)) + ligne[len(marge.group(0)):]
        lignes.append(ligne)
    return '<br/>'.join(lignes)


def _styles():
    corps = ParagraphStyle(
        'ImagerieCorps', fontName='Helvetica', fontSize=12, leading=17,
        textColor=colors.black)
    ligne = ParagraphStyle('ImagerieLigne', parent=corps, spaceAfter=10)
    # La dernière ligne du bloc patient garde le même écart que les autres :
    # l'espace avant le titre se règle sur le titre lui-même.
    ligne_fin = ParagraphStyle('ImagerieLigneFin', parent=corps, spaceAfter=10)
    nom = ParagraphStyle('ImagerieNom', parent=corps, fontName='Helvetica-Bold')
    date = ParagraphStyle('ImagerieDate', parent=corps, alignment=TA_RIGHT)
    titre = ParagraphStyle(
        'ImagerieTitre', parent=corps, fontName='Helvetica-Bold',
        alignment=TA_CENTER, spaceBefore=12, spaceAfter=8)
    protocole = ParagraphStyle(
        'ImagerieProtocole', parent=corps, leading=16.5, leftIndent=0.8 * cm)
    # LE BLOC CONCLUSION EST SERRÉ (tâche 154) : le libellé reste séparé du
    # compte rendu, et son contenu le suit de près. Un interligne de 14 et un
    # faible écart suppriment le vide excessif sans coller les deux textes.
    conclusion = ParagraphStyle('ImagerieConclusionTitre', parent=corps,
                                fontName='Helvetica-Bold', leading=14,
                                spaceBefore=2, spaceAfter=4)
    # LE CONTENU DE LA CONCLUSION EST EN GRAS, comme le demande le modèle. Le
    # libellé « Conclusion : » et le texte forment ainsi un bloc visuellement
    # distinct du compte rendu, sans grand vide entre eux.
    conclusion_texte = ParagraphStyle(
        'ImagerieConclusionTexte', parent=corps, fontName='Helvetica-Bold',
        leading=16.5, leftIndent=0.8 * cm)
    droite = ParagraphStyle('ImagerieDroite', parent=corps, alignment=TA_RIGHT)
    droite_gras = ParagraphStyle('ImagerieDroiteGras', parent=droite,
                                 fontName='Helvetica-Bold')
    petit_gris = ParagraphStyle('ImageriePetitGris', parent=droite,
                                fontName='Helvetica-Oblique', fontSize=9,
                                leading=12, textColor=GRIS)
    return {
        'corps': corps, 'ligne': ligne, 'ligne_fin': ligne_fin, 'nom': nom,
        'date': date, 'titre': titre, 'protocole': protocole,
        'conclusion': conclusion, 'conclusion_texte': conclusion_texte,
        'droite': droite, 'droite_gras': droite_gras,
        'petit_gris': petit_gris,
    }


def _ligne(libelle, valeur, style):
    return Paragraph('<b>%s :</b> %s' % (escape(libelle), _html(valeur)), style)


def _logo_pour_impression(chemin):
    """Le logo configuré, débarrassé de ses marges transparentes.

    LE FICHIER DE LA SOCIÉTÉ N'EST PAS MODIFIÉ : on en produit une copie
    temporaire, recadrée sur les pixels visibles. Sans cela, un logo dont le
    canevas contient de larges zones transparentes s'imprime tout petit — le
    cadre réservé par le modèle est rempli par du vide, pas par la marque.
    Si le recadrage échoue, ou ne change rien, le chemin d'origine est rendu :
    le rapport s'imprime dans tous les cas.

    Rend `(chemin_a_dessiner, chemin_temporaire_a_supprimer)`.
    """
    if not chemin:
        return None, None
    try:
        from PIL import Image as PILImage, ImageChops
        image = PILImage.open(chemin).convert('RGBA')
        # Un simple `getbbox()` retient le moindre pixel non nul : les halos
        # anti-aliasés d'un canevas transparent suffisent à lui faire couvrir
        # toute l'image. On ne garde donc que les pixels RÉELLEMENT visibles.
        alpha = image.getchannel('A')
        zone = alpha.point(lambda a: 255 if a > 10 else 0).getbbox()
        if zone is None:
            blanc = PILImage.new('RGB', image.size, 'white')
            ecart = ImageChops.difference(image.convert('RGB'), blanc)
            zone = ecart.convert('L').point(
                lambda p: 255 if p > 8 else 0).getbbox()
        if zone is None:
            return chemin, None
        if zone == (0, 0) + image.size:
            return chemin, None
        temporaire = tempfile.NamedTemporaryFile(suffix='.png', delete=False)
        # Fermer AVANT d'écrire : sous Windows, un fichier encore ouvert par
        # `NamedTemporaryFile` ne peut pas être rouvert pour l'enregistrement.
        temporaire.close()
        image.crop(zone).save(temporaire.name)
        return temporaire.name, temporaire.name
    except Exception:
        return chemin, None


def _entete_et_pied(succursale, logo):
    """Rend le couple de callbacks dessinant le modèle sur chaque page."""
    largeur, hauteur = A4

    def dessiner(canvas, document):
        canvas.saveState()

        # ── EN-TÊTE : le logo de la société, puis le filet bleu ────────────
        if logo:
            dessiner_logo(canvas, logo, x=MARGE, y=hauteur - 62,
                          largeur=4.9 * cm, hauteur=1.6 * cm)
        else:
            # Absence EXPLICITE : aucun logo inventé, mais le document dit
            # pourquoi la zone est vide.
            canvas.setFillColor(GRIS)
            canvas.setFont('Helvetica-Oblique', 8)
            canvas.drawString(MARGE, hauteur - 46, 'Logo non renseigné')
        canvas.setStrokeColor(BLEU_FILE)
        canvas.setLineWidth(1.2)
        canvas.line(0, hauteur - HAUT_LIGNE_BLEUE, largeur,
                    hauteur - HAUT_LIGNE_BLEUE)

        # ── PIED : le filet orange et les coordonnées administratives ──────
        canvas.setStrokeColor(ORANGE_FILE)
        canvas.setLineWidth(1.2)
        canvas.line(0, HAUT_LIGNE_ORANGE, largeur, HAUT_LIGNE_ORANGE)
        lignes = (lignes_pied_legal(succursale)
                  or identite_pied_de_page(succursale))
        canvas.setFillColor(colors.black)
        y = HAUT_LIGNE_ORANGE - 16
        for ligne in lignes:
            # Une raison sociale ou une adresse longue est réduite jusqu'à
            # tenir dans la largeur utile : elle ne doit jamais déborder.
            taille = 8.5
            while (taille > 6 and stringWidth(ligne, 'Helvetica-Bold', taille)
                   > largeur - 2 * MARGE):
                taille -= 0.5
            canvas.setFont('Helvetica-Bold', taille)
            canvas.drawCentredString(largeur / 2.0, y, ligne)
            y -= 12.5
        canvas.restoreState()

    return dessiner


def generer_rapport_imagerie_pdf(resultat):
    """Rend les octets du PDF du rapport d'un résultat d'imagerie."""
    demande = resultat.examEffect
    patient = resultat.patient or (demande.patient if demande else None)
    succursale = ((demande.sirccussal if demande else None)
                  or (patient.sirccussal if patient else None))
    specialiste = _specialiste(resultat)
    signature = signature_de(specialiste) if specialiste else None
    logo, logo_temporaire = _logo_pour_impression(logo_de(succursale))

    s = _styles()
    # LE CADRE DE `SimpleDocTemplate` RÉSERVE 6 POINTS DE CHAQUE CÔTÉ. La largeur
    # réellement disponible pour le contenu est donc inférieure de 12 points à
    # `A4 - 2 × marge`. Le tableau du nom doit s'y conformer : plus large que le
    # cadre, il débordait à GAUCHE, et le nom ne commençait pas sur la même
    # colonne que les paragraphes suivants.
    PADDING_CADRE = 6
    largeur_utile = A4[0] - 2 * MARGE - 2 * PADDING_CADRE

    # ── IDENTITÉ DU PATIENT (ordre du modèle) ─────────────────────────────
    # Nom en gras et date du rapport à droite, sur la MÊME ligne. Le tableau
    # porte l'alignement : un `Paragraph` seul ne peut pas tenir deux alignements.
    nom_date = Table(
        [[Paragraph(escape(patient.nom or '—') if patient else '—', s['nom']),
          Paragraph(_html(_ligne_date(resultat, succursale)), s['date'])]],
        colWidths=[largeur_utile * 0.55, largeur_utile * 0.45])
    nom_date.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
    ]))

    age = _age_texte(patient.date_nais) if patient else ''
    sexe = patient.sexe_libelle if patient else ''
    age_sexe = ', '.join(partie for partie in (age or '—', sexe) if partie)

    examen_nom = (demande.examen.examen
                  if demande and demande.examen else '—')

    story = [
        nom_date,
        Spacer(1, 7),
        _ligne('Âge', age_sexe, s['ligne']),
        # « Clinique » reprend la note clinique du médecin demandeur, comme dans
        # le modèle — et non le nom de l'établissement, qui vit dans le pied.
        _ligne('Clinique', demande.comment if demande else '', s['ligne']),
        _ligne('Examen demandé', examen_nom, s['ligne']),
        _ligne('Médecin demandeur', _demandeur(resultat), s['ligne_fin']),
        # ── TITRE DE L'EXAMEN : majuscules, gras, souligné, centré ─────────
        Paragraph('<b><u>%s</u></b>' % escape(str(examen_nom).upper()),
                  s['titre']),
        # ── COMPTE RENDU : retours à la ligne du spécialiste préservés ────
        Paragraph(_html(resultat.resultat), s['protocole']),
        # ── CONCLUSION ────────────────────────────────────────────────────
        Paragraph('<b>Conclusion :</b>', s['conclusion']),
        Paragraph(_html(resultat.interpretation), s['conclusion_texte']),
        Spacer(1, 6),
    ]

    # ── IDENTIFICATION DU SPÉCIALISTE, EN BAS À DROITE ────────────────────
    if signature:
        try:
            image = Image(signature, width=4.8 * cm, height=1.6 * cm,
                          kind='proportional')
            image.hAlign = 'RIGHT'
            story.append(image)
        except Exception:
            story.append(Paragraph(
                "Aucune signature enregistrée pour le spécialiste.",
                s['petit_gris']))
    elif specialiste:
        # ABSENCE EXPLICITE : jamais la signature d'un autre médecin, jamais une
        # signature générique. Le rapport le dit, et reste imprimable.
        story.append(Paragraph(
            "Aucune signature enregistrée pour le spécialiste.",
            s['petit_gris']))

    if specialiste:
        story.append(Paragraph(
            '<b><u>%s</u></b>' % escape(specialiste.Nom or '—'),
            s['droite']))
        specialite = (specialiste.specialite_affichee or '').strip()
        if specialite:
            story.append(Paragraph(escape(specialite), s['droite']))
        cnom = (specialiste.numero_ordre or '').strip()
        story.append(Paragraph(
            'CNOM : %s' % escape(cnom or '—'), s['droite']))
    else:
        story.append(Paragraph('<b><u>—</u></b>', s['droite']))

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        leftMargin=MARGE, rightMargin=MARGE,
        topMargin=HAUTEUR_ENTETE, bottomMargin=HAUTEUR_PIED,
        pageCompression=0,
        title='Rapport d’imagerie — %s' % (patient.nom if patient else 'patient'),
        author=(specialiste.Nom if specialiste else 'Zola Médical'),
    )
    callback = _entete_et_pied(succursale, logo)
    try:
        doc.build(story, onFirstPage=callback, onLaterPages=callback)
    finally:
        if logo_temporaire:
            try:
                os.unlink(logo_temporaire)
            except OSError:
                pass
    pdf = buffer.getvalue()
    buffer.close()
    return pdf


def generer_et_enregistrer_rapport(resultat, force=False):
    """Génère et enregistre le rapport, sans écraser une version historique."""
    if resultat is None:
        return None
    if resultat.rapport_pdf and not force:
        return resultat.rapport_pdf
    pdf = generer_rapport_imagerie_pdf(resultat)
    nom = 'rapport_imagerie_%s.pdf' % resultat.id
    resultat.rapport_pdf.save(nom, ContentFile(pdf), save=False)
    resultat.rapport_genere_at = timezone.now()
    resultat.save(update_fields=['rapport_pdf', 'rapport_genere_at',
                                 'updated_at'])
    return resultat.rapport_pdf
