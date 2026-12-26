"""LA MISE EN FORME DES RAPPORTS — UNE SEULE DÉFINITION POUR TOUT LE PROJET.

POURQUOI CE FICHIER. Neuf documents dessinaient leur en-tête chacun pour soi :
quatre modules (`patient_reports`, `reports_generator`, `stock_reports`, et les
feuilles écrites dans `views.py`) recopiaient la même palette, la même position
de logo, le même libellé de date — et trois hauteurs de bandeau différentes
avaient déjà divergé (2,5 cm, 2,8 cm et 4,3 cm) pour un résultat identique à
l'œil. Une correction demandée sur « l'en-tête » supposait donc de la répéter
neuf fois, avec la certitude d'en oublier.

RÉGLER LA MISE EN FORME ICI, ET NULLE PART AILLEURS. Les constantes ci-dessous
sont le SEUL endroit où se règlent :

  * la COULEUR et le FOND de l'en-tête (`ENTETE_FOND`) ;
  * la COULEUR DU TEXTE de l'en-tête (`ENTETE_TEXTE`) ;
  * sa HAUTEUR (`ENTETE_HAUTEUR`) et ses MARGES (`ENTETE_MARGE`) ;
  * la TAILLE DU LOGO (`ENTETE_LOGO_LARGEUR`, `ENTETE_LOGO_HAUTEUR`) ;
  * la PALETTE des tableaux et des titres (`THEME_*`).

Chacune se répercute sur TOUS les rapports, puisqu'aucun ne dessine plus son
propre en-tête. `report_logo.py` reste sous ce module : il porte les primitives
du logo et du pied de page, dont celui-ci dépend.
"""
from datetime import datetime
from xml.sax.saxutils import escape

from django.utils import timezone

from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, Table, TableStyle

from .report_logo import (dessiner_logo, dessiner_pied_de_page,  # noqa: F401
                          identite_document, logo_de, taille_logo)

# ---------------------------------------------------------------------------
# PALETTE — la même pour tous les documents du projet.
# ---------------------------------------------------------------------------
THEME_PRIMARY = colors.HexColor('#4A6FA5')    # Bleu médical : titres, filets
THEME_SECONDARY = colors.HexColor('#6B8CBF')  # Bleu clair : en-têtes de tableau
THEME_ACCENT = colors.HexColor('#2E4A6F')     # Bleu foncé : accents
THEME_LIGHT = colors.HexColor('#E8EEF5')      # Gris bleuté : fonds alternés
THEME_GRAY = colors.HexColor('#6C757D')       # Gris : mentions secondaires
THEME_SUCCESS = colors.HexColor('#28A745')
THEME_WARNING = colors.HexColor('#FFC107')
THEME_DANGER = colors.HexColor('#DC3545')
THEME_INFO = colors.HexColor('#17A2B8')

# ---------------------------------------------------------------------------
# EN-TÊTE
# ---------------------------------------------------------------------------
# PAS DE FOND COLORÉ. Le bandeau bleu plein qui portait le logo est supprimé :
# un aplat sombre sur toute la largeur coûtait de l'encre et écrasait le texte.
# Mettre `ENTETE_FOND` à une couleur le rétablirait — pour TOUS les documents.
ENTETE_FOND = None

# TEXTE NOIR, et non plus blanc : le blanc n'était lisible QUE sur l'aplat bleu.
# Le retirer sans changer la couleur aurait rendu le titre du document invisible.
ENTETE_TEXTE = colors.black

ENTETE_MARGE = 1.5 * cm
# Le logo est dessiné en POINTS, comme dans les gabarits : 1 pixel CSS vaut
# 0,75 point (96 px/pouce, 72 points/pouce). 150 px = 112,5 points = 3,97 cm.
PX = 0.75
ENTETE_LOGO_HAUTEUR = 150 * PX
ENTETE_LOGO_LARGEUR = 6.25 * cm
# Air laissé au-dessus et au-dessous du logo dans le bandeau.
ENTETE_PADDING = 0.25 * cm

# LA HAUTEUR DE L'EN-TÊTE SE DÉDUIT DU LOGO, elle ne se règle plus à part.
#
# Elle valait 2,5 cm pendant que le logo pouvait atteindre 3,5 cm : il dépassait
# donc sous le bandeau, et c'est là qu'il venait chevaucher le titre du document.
# Les deux valeurs étant liées, les régler séparément laissait reparaître le
# défaut à la première retouche de l'une ou de l'autre. Agrandir le logo ajuste
# désormais l'en-tête tout seul.
ENTETE_HAUTEUR = ENTETE_LOGO_HAUTEUR + 2 * ENTETE_PADDING

ENTETE_FONT = 'Helvetica'
ENTETE_FONT_TITRE = 'Helvetica-Bold'
ENTETE_TAILLE_TEXTE = 9
ENTETE_TAILLE_DATE = 10


def _maintenant():
    """L'instant présent, DANS LE FUSEAU DE L'APPLICATION (tâche 104, §2).

    `datetime.now()` rend l'heure locale du PROCESSUS — celle du système
    d'exploitation. Si le serveur est réglé sur UTC et l'application sur
    « Africa/Kinshasa », la date imprimée peut désigner la VEILLE : un document
    édité à 00 h 30 à Kinshasa porte alors la date de la veille, et un rapport
    daté du mauvais jour ne se classe plus.

    `timezone.localtime()` rend l'heure du fuseau DÉCLARÉ dans `settings`
    (`TIME_ZONE`), celui que l'application utilise partout ailleurs pour ses
    dates. C'est donc la même horloge que les autres écrans.

    LE REPLI EXISTE POUR `USE_TZ = False` : dans ce cas, `timezone.localtime()`
    lève une ValueError sur une date naïve. On rend alors l'heure du processus,
    qui est la seule disponible — et qui est correcte, puisque sans fuseau
    Django n'en applique aucun.
    """
    try:
        return timezone.localtime()
    except Exception:
        return datetime.now()


def dessiner_entete(canvas, largeur, hauteur, logo=None, quand=None):
    """LE BANDEAU DE TOUS LES DOCUMENTS — le logo, la date et l'heure.

    `largeur` / `hauteur` sont celles de la page ; `quand` permet de figer la
    date (par défaut, l'instant présent).

    LE TITRE DU DOCUMENT N'EST PAS ÉCRIT ICI, ET NE DOIT PAS Y REVENIR. Chaque
    document imprime déjà le sien, en pleine largeur, dans son corps — sous le
    bandeau. L'y ajouter une seconde fois, en petit, le faisait APPARAÎTRE EN
    DOUBLE, la petite occurrence se superposant au logo : deux titres pour un
    même document, dont un illisible. L'en-tête ne porte donc que ce que le
    corps ne dit pas : l'image de la société et la date d'impression.

    AUCUN APLAT DE FOND par défaut (`ENTETE_FOND is None`) : un simple FILET
    sépare l'en-tête du corps, ce qui suffit à structurer la page sans aplat.
    Le logo est centré sur la hauteur du bandeau d'après SA taille réelle — une
    société sans logo ne décale donc rien.
    """
    canvas.saveState()
    quand = quand or _maintenant()

    if ENTETE_FOND is not None:
        canvas.setFillColor(ENTETE_FOND)
        canvas.rect(0, hauteur - ENTETE_HAUTEUR, largeur, ENTETE_HAUTEUR,
                    fill=1, stroke=0)

    # Le filet est ce qui remplace l'aplat : sans lui, l'en-tête flotterait.
    canvas.setStrokeColor(THEME_LIGHT)
    canvas.setLineWidth(1)
    canvas.line(0, hauteur - ENTETE_HAUTEUR, largeur, hauteur - ENTETE_HAUTEUR)

    # LE LOGO EST CENTRÉ VERTICALEMENT sur le bandeau, d'après SA hauteur : il ne
    # peut donc pas en sortir, quelle que soit la forme de l'image.
    _logo_l, logo_h = taille_logo(logo, ENTETE_LOGO_LARGEUR, ENTETE_LOGO_HAUTEUR)
    dessiner_logo(canvas, logo, x=ENTETE_MARGE,
                  y=hauteur - (ENTETE_HAUTEUR + logo_h) / 2,
                  largeur=ENTETE_LOGO_LARGEUR, hauteur=ENTETE_LOGO_HAUTEUR)

    # Date et heure, centrées elles aussi sur la hauteur du bandeau.
    centre = hauteur - ENTETE_HAUTEUR / 2
    canvas.setFillColor(ENTETE_TEXTE)
    canvas.setFont(ENTETE_FONT_TITRE, ENTETE_TAILLE_DATE)
    canvas.drawRightString(largeur - ENTETE_MARGE, centre + 0.18 * cm,
                           quand.strftime('%d/%m/%Y'))
    canvas.setFont(ENTETE_FONT, ENTETE_TAILLE_TEXTE)
    canvas.drawRightString(largeur - ENTETE_MARGE, centre - 0.18 * cm,
                           quand.strftime('%H:%M:%S'))

    canvas.restoreState()


def dessiner_entete_et_pied(canvas, doc, surcu, logo=None, mention=None):
    """Le raccourci employé comme `onFirstPage` / `onLaterPages`.

    En-tête PUIS pied de page — l'ordre compte : le pied réécrit la couleur du
    texte, et un en-tête dessiné après lui hériterait de la mauvaise.
    """
    largeur, hauteur = doc.pagesize
    # `mention` n'est PAS transmise à l'en-tête : le titre du document vit dans
    # le corps, une seule fois. Le PIED, lui, la reprend — c'est là qu'un
    # document détaché de sa liasse dit encore de quoi il s'agit.
    dessiner_entete(canvas, largeur, hauteur, logo=logo)
    dessiner_pied_de_page(canvas, surcu, largeur, page=doc.page, mention=mention)


def styles_de_base():
    """Les styles de paragraphe communs, prêts à l'emploi.

    Rend un `StyleSheet` enrichi de trois styles nommés — `TitreDocument`,
    `SousTitre`, `MentionLegale` — que les documents utilisent au lieu de
    redéfinir chacun les leurs.
    """
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name='TitreDocument', parent=styles['Heading1'],
                              fontSize=14, textColor=THEME_PRIMARY,
                              alignment=1, spaceAfter=12))
    styles.add(ParagraphStyle(name='SousTitre', parent=styles['Normal'],
                              fontSize=11, textColor=THEME_PRIMARY,
                              fontName='Helvetica-Bold', spaceBefore=8,
                              spaceAfter=6))
    styles.add(ParagraphStyle(name='MentionLegale', parent=styles['Normal'],
                              fontSize=8, textColor=THEME_GRAY, alignment=1))
    return styles


# ---------------------------------------------------------------------------
# IDENTITÉ DU PATIENT — LE MÊME TABLEAU DANS TOUS LES RAPPORTS (tâche 104, §1)
# ---------------------------------------------------------------------------
# Jusqu'ici chaque rapport construisait le sien : quatre colonnes ici, six
# là, des libellés tantôt longs (« Date de naissance : ») tantôt courts
# (« Naissance : »), et des marges internes différentes — 2 points de padding
# d'un côté, davantage de l'autre. Trois documents, trois présentations, pour la
# même information.
#
# LES LARGEURS SONT DIMINUÉES SUR LES LIBELLÉS (3 -> 2,8 cm) ET AUGMENTÉES SUR
# LES VALEURS (6 -> 6,2 cm) : c'est de là que venait l'espace excessif entre un
# libellé et sa valeur — la valeur commençait à la fin de la colonne du libellé,
# que celui-ci remplisse la place ou non. Les marges internes passent de 2 à 1
# point en vertical, ce qui resserre les lignes sans les tasser.
#
# POURQUOI « Naissance : » ET NON « Date de naissance : » : ReportLab ne coupe
# pas le texte brut d'une cellule, il DÉBORDE sur la colonne suivante. À 10
# points, « Date de naissance : » mesure environ 2,75 cm et frôlait la limite —
# le libellé serait passé sous sa valeur. Le mot court dit la même chose et
# laisse la marge nécessaire.
# TÂCHE 105, §1 — ENCORE UN PEU PLUS RAPPROCHÉS.
#
# La colonne des libellés passe de 2,8 à 2,5 cm : assez pour le plus long d'entre
# eux (« Prescripteur: », environ 2,3 cm en gras à 10 points), sans laisser
# traîner la marge qui séparait « Code: » de sa valeur. Les 0,3 cm rendus vont
# aux valeurs, qui en ont besoin quand elles sont longues.
#
# `RIGHTPADDING` tombe à 0 du même côté : deux points de marge interne, sur
# quatre colonnes, c'était encore de la distance entre un libellé et sa valeur.
IDENTITE_LARGEUR_LIBELLE = 2.5 * cm
IDENTITE_LARGEUR_VALEUR = 6.5 * cm


def tableau_identite(paires, largeur_libelle=None, largeur_valeur=None,
                     bordures=True, interligne=None):
    """Le tableau d'identité COMMUN, à partir de couples (libellé, valeur).

    Les couples sont rangés DEUX PAR LIGNE, dans l'ordre où ils sont donnés —
    l'appelant décide donc de ce qu'il montre et dans quel ordre, mais pas de la
    façon dont c'est présenté. C'est ce qui permet aux trois rapports de garder
    leur contenu propre tout en ayant exactement la même allure.

    Un nombre impair de couples est accepté : la dernière ligne garde une paire
    vide à droite, plutôt que d'obliger chaque appelant à compléter.

    `bordures` ENCADRE les informations : lignes et colonnes tracées, comme sur
    le compte rendu biologique de référence.

    ELLE VAUT VRAI PAR DÉFAUT, ET C'EST DÉSORMAIS LA RÈGLE COMMUNE. La tâche 109,
    §2 l'avait introduite pour le seul compte rendu du laboratoire, en option —
    les autres documents gardaient leur présentation. La consigne a changé :
    « les en-têtes d'identification de tous les rapports travaillés ensemble
    doivent maintenant suivre celui du compte rendu, c'est-à-dire être encadrés
    dans un tableau ». Le cadre est donc le défaut, et il n'y a plus qu'UNE
    allure d'en-tête dans l'application — ce que ce composant existe pour
    garantir.

    `bordures=False` reste possible, pour un document à qui le cadre ne
    conviendrait pas.

    `interligne` règle le rembourrage VERTICAL, en points. Il vaut 1 par défaut —
    la compacité obtenue par la tâche 104 — et davantage quand le cadre est
    demandé : sans cela, le filet viendrait toucher le texte.
    """
    largeur_libelle = largeur_libelle or IDENTITE_LARGEUR_LIBELLE
    largeur_valeur = largeur_valeur or IDENTITE_LARGEUR_VALEUR

    # LES CELLULES SONT DES `Paragraph`, ET C'EST INDISPENSABLE : ReportLab ne
    # coupe PAS le texte brut d'une cellule, il DÉBORDE sur la colonne voisine.
    # Une profession longue (« AGENT DE CREDIT PRINCIPAL ») empiétait donc sur le
    # libellé suivant. Un `Paragraph` replie le texte dans sa colonne, quelle que
    # soit sa longueur — c'est la condition du §1 : « évite les chevauchements,
    # même lorsque les valeurs sont longues ».
    base = getSampleStyleSheet()
    style_libelle = ParagraphStyle('IdentiteLibelle', parent=base['Normal'],
                                   fontName='Helvetica-Bold', fontSize=10,
                                   leading=12, textColor=THEME_PRIMARY)
    style_valeur = ParagraphStyle('IdentiteValeur', parent=base['Normal'],
                                  fontSize=10, leading=12)

    def cellule(texte, style):
        return Paragraph(escape(str(texte)), style) if texte not in (None, '') else ''

    couples = list(paires)
    lignes = []
    for i in range(0, len(couples), 2):
        gauche = couples[i]
        droite = couples[i + 1] if i + 1 < len(couples) else ('', '')
        lignes.append([cellule(gauche[0], style_libelle),
                       cellule(gauche[1], style_valeur),
                       cellule(droite[0], style_libelle),
                       cellule(droite[1], style_valeur)])

    table = Table(lignes, colWidths=[largeur_libelle, largeur_valeur,
                                     largeur_libelle, largeur_valeur])
    # LE REMBOURDAGE VERTICAL suit le cadre : 1 point sans lui (la compacité de la
    # tâche 104), 3 avec — sinon le filet supérieur touche le haut des lettres.
    interligne = 1 if interligne is None else interligne
    if bordures and interligne == 1:
        interligne = 3

    style = [
        # Les libellés sont en gras et colorés, les valeurs en romain : la même
        # hiérarchie que partout ailleurs dans l'application.
        ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
        ('FONTNAME', (2, 0), (2, -1), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 10),
        ('TEXTCOLOR', (0, 0), (0, -1), THEME_PRIMARY),
        ('TEXTCOLOR', (2, 0), (2, -1), THEME_PRIMARY),
        # Marges resserrées : c'est le principal gain de compacité (tâche 104, §1).
        ('TOPPADDING', (0, 0), (-1, -1), interligne),
        ('BOTTOMPADDING', (0, 0), (-1, -1), interligne),
        # Aucune marge à droite des libellés : la valeur commence au plus près
        # (tâche 105, §1). Les valeurs, elles, gardent un filet de 4 points avant
        # la paire suivante — sans lui, deux informations se colleraient.
        ('RIGHTPADDING', (0, 0), (0, -1), 0),
        ('RIGHTPADDING', (2, 0), (2, -1), 0),
        ('RIGHTPADDING', (1, 0), (1, -1), 4),
        ('RIGHTPADDING', (3, 0), (3, -1), 4),
        # Une valeur longue s'aligne en haut, comme son libellé.
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        # LE TEXTE EST DÉCALÉ DU FILET quand il y en a un : collé à la ligne, il
        # se lirait mal. C'est la seule marge horizontale ajoutée, et elle ne
        # concerne que le document encadré.
        ('LEFTPADDING', (0, 0), (-1, -1), 4 if bordures else 0),
    ]
    if bordures:
        # GRILLE COMPLÈTE (tâche 109, §2) : c'est ce que la tâche appelle
        # « encadrer par un tableau (les lignes et les colonnes) ». Le filet est
        # clair et fin — un cadre administratif, pas une grille de tableau de
        # données — et le contour est plus marqué que l'intérieur.
        style += [
            ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#B9C6D8')),
            ('BOX', (0, 0), (-1, -1), 0.9, THEME_PRIMARY),
            ('BACKGROUND', (0, 0), (0, -1), THEME_LIGHT),
            ('BACKGROUND', (2, 0), (2, -1), THEME_LIGHT),
        ]
    table.setStyle(TableStyle(style))
    return table


def marge_haute():
    """La marge supérieure à donner au document pour dégager l'en-tête.

    À utiliser comme `topMargin` de `SimpleDocTemplate`. La calculer ICI évite
    qu'une hauteur d'en-tête modifiée ne fasse passer le titre du document
    SOUS le bandeau, document par document.
    """
    return ENTETE_HAUTEUR + 0.6 * cm
