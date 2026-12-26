"""L'IDENTITÉ DE LA SOCIÉTÉ, EN TÊTE DES DOCUMENTS.

POURQUOI CE FICHIER. Quatre modules impriment un document — `reports_generator`,
`patient_reports`, `stock_reports` et la feuille de rapports infirmier de
`views.py` — et chacun dessine son propre bandeau. Recopier l'appel de dessin
dans les quatre aurait produit quatre façons d'insérer la même image, qui
finissent toujours par diverger : l'un avec un `try`, l'autre sans, un troisième
avec des marges différentes.

Une seule définition, donc, et elle porte DEUX règles :

  * LE LOGO VIENT DE LA SOCIÉTÉ, pas de la succursale (`Sirccussal.societe`) :
    une même personne morale imprime le même en-tête sur tous ses sites ;

  * UN LOGO NE FAIT JAMAIS ÉCHOUER UN DOCUMENT. Fichier absent, image illisible,
    format inconnu : on imprime sans logo. Une ordonnance ou un dossier patient
    qui ne sort pas parce qu'une image manque serait une panne provoquée par une
    décoration.

NOM, ADRESSE ET LOGO : `identite_document` (tâche 62). `logo_de` ne rend que le
chemin de l'image ; c'est `identite_document` qui rend l'identité COMPLÈTE et
que doit appeler un en-tête. Elle lit le NOM et l'ADRESSE dans la SOCIÉTÉ : un
nom écrit dans le code serait faux dès la deuxième société installée.

LE NOM ET L'ADRESSE SONT AU PIED DE PAGE, plus dans le bandeau (tâche 62, §2).
`dessiner_pied_de_page` les y écrit, centrés, sur CHAQUE page et pour TOUS les
documents : le bandeau ne porte plus que le logo et le titre du document. Une
seule définition, donc, pour les huit en-têtes du projet — un document ajouté
demain hérite du même pied sans rien recopier.
"""
from reportlab.lib.units import cm

# TAILLE ET PLACE DU CACHET DANS LE PIED DE PAGE (tâche 124).
#
# UNE SEULE DÉFINITION pour tous les rapports : le cachet est contenu dans un
# carré, à droite, en respectant la marge de pied de chaque document. Il est
# dessiné APRÈS le texte : un cachet qui chevauche légèrement une ligne reste
# lisible, tandis qu'un texte par-dessus le cachet le rendrait illisible.
TAILLE_CACHET = 1.6 * cm
# 1,35 cm : au-dessus des mentions basses de 7 points que certains rapports
# écrivent à 1 cm (`patient_reports`, `reports_generator`), et dans la bande du
# pied de page commun.
BAS_CACHET = 1.35 * cm
ECART_CACHET = 0.3 * cm


def _chemin_image(champ):
    """Chemin local d'un champ image, ou `None`. Ne lève jamais."""
    if not champ:
        return None
    try:
        # `.path` lève si le fichier n'est plus là (base reprise, média
        # déplacé) : on préfère un rapport sans image à un rapport qui plante.
        return champ.path
    except (ValueError, NotImplementedError):
        return None
    except Exception:
        return None


def nom_image(champ):
    """Le NOM stocké d'un champ image (`logos/x.png`), ou `''`.

    C'est ce nom — et non un chemin absolu — que l'instantané d'un certificat
    conserve : il reste valable quel que soit le répertoire de déploiement.
    """
    if not champ:
        return ''
    try:
        return getattr(champ, 'name', '') or ''
    except Exception:
        return ''


def chemin_stocke(nom):
    """Le chemin local du fichier `nom`, ou `None`. Ne lève jamais.

    Sert à relire les images FIGÉES dans l'instantané d'un certificat délivré.
    Les stockages locaux du projet exposent `.path` ; un stockage qui n'en a
    pas ne fait jamais échouer le document — il s'imprime sans l'image.
    """
    if not nom:
        return None
    try:
        from django.core.files.storage import default_storage
        return default_storage.path(nom)
    except Exception:
        return None


def flux_image(nom):
    """Le contenu d'une image stockée, en mémoire, ou `None`.

    ReportLab lit les images depuis un flux : cette fonction lui en donne un
    sans exiger que le fichier soit sur un disque local accessible.
    """
    if not nom:
        return None
    try:
        from io import BytesIO

        from django.core.files.storage import default_storage
        with default_storage.open(nom, 'rb') as fichier:
            return BytesIO(fichier.read())
    except Exception:
        return None


def logo_de(surcu):
    """Le logo à imprimer pour cette succursale — celui de SA société.

    Répond `None` dès qu'il n'y a pas de logo : société absente (les succursales
    antérieures n'en ont pas), champ vide, ou fichier introuvable sur le disque.
    L'appelant n'a donc aucune condition à écrire.
    """
    societe = getattr(surcu, 'societe', None) if surcu is not None else None
    return _chemin_logo(societe)


def _chemin_logo(societe):
    """Chemin du logo de cette société, ou None. Ne lève jamais."""
    return _chemin_image(getattr(societe, 'logo', None) if societe is not None
                         else None)


def cachet_de(surcu):
    """Le cachet OFFICIEL de la société de cette succursale, ou `None`.

    Comme le logo, il appartient à la personne morale : deux sites d'une même
    société apposent le même. Aucune image n'est inventée, et son absence ne
    fait jamais échouer un rapport.
    """
    societe = getattr(surcu, 'societe', None) if surcu is not None else None
    return _chemin_image(getattr(societe, 'cachet', None) if societe is not None
                         else None)


def signature_de(medecin):
    """La signature IMAGE d'un praticien, ou `None`.

    La fiche `Medecin` la porte (tâche 124) : c'est donc celle du médecin qui a
    réellement établi le document, et non une signature générique du centre.
    """
    return _chemin_image(getattr(medecin, 'signature', None)
                         if medecin is not None else None)


def identite_document(surcu):
    """`(nom, adresse, logo)` de l'établissement ÉMETTEUR, pour un en-tête.

    SOURCE DE VÉRITÉ : LA BASE. Aucun nom de société n'est écrit ici — deux
    sociétés qui utilisent la même installation impriment chacune le sien, et un
    renommage en base suffit.

    LA SOCIÉTÉ D'ABORD, LA SUCCURSALE EN REPLI. Le document est signé par la
    personne morale : son `libelle` et son `adresse` passent donc en premier. La
    succursale reprend la main quand la société n'est pas renseignée — c'est le
    cas des installations antérieures — ou quand le champ est vide, pour qu'un
    en-tête ne se retrouve jamais sans nom à imprimer.

    Aucune exception ne remonte : sans succursale (utilisateur non rattaché), les
    valeurs restent vides et le document s'imprime.
    """
    societe = getattr(surcu, 'societe', None) if surcu is not None else None

    nom = (getattr(societe, 'libelle', '') or '').strip()
    adresse = (getattr(societe, 'adresse', '') or '').strip()
    if not nom:
        nom = (getattr(surcu, 'designation', '') or '').strip()
    if not adresse:
        adresse = (getattr(surcu, 'adresse', '') or '').strip()

    return nom, adresse, _chemin_logo(societe)


def taille_logo(chemin, largeur_max, hauteur_max):
    """`(largeur, hauteur)` que le logo occupera RÉELLEMENT dans cette case.

    ReportLab réduit l'image pour la faire tenir dans la case sans la déformer
    (`preserveAspectRatio`) : la taille occupée n'est donc pas celle de la case,
    et un appelant qui veut CENTRER cette image sur une bande doit la connaître —
    centrer la case au lieu de l'image laisse un décalage visible dès que le logo
    n'a pas les proportions de sa case.

    Répond `(0, 0)` sans image, ou si ses dimensions sont illisibles : le
    document s'imprime alors comme s'il n'y avait pas de logo.
    """
    if not chemin:
        return 0.0, 0.0
    try:
        from reportlab.lib.utils import ImageReader
        largeur, hauteur = ImageReader(chemin).getSize()
        if not largeur or not hauteur:
            return 0.0, 0.0
        # LA MÊME règle que `preserveAspectRatio` : le facteur le plus
        # contraignant des deux. La recalculer autrement ferait diverger le texte
        # de l'image qu'il suit.
        echelle = min(largeur_max / float(largeur), hauteur_max / float(hauteur))
        return largeur * echelle, hauteur * echelle
    except Exception:
        return 0.0, 0.0


def identite_pied_de_page(surcu):
    """Les lignes d'identité à imprimer en pied de page : succursale, puis société.

    DEUX LIGNES, DANS CET ORDRE : le SITE où le patient a été reçu (son nom et son
    adresse), puis la PERSONNE MORALE qui signe le document. C'est ce que la
    feuille doit porter en bas — un document détaché de sa liasse doit dire de
    quel établissement il vient.

    Une ligne dont le nom ET l'adresse sont vides est omise, et deux lignes
    identiques ne sont imprimées qu'une fois : une société non renseignée, ou une
    succursale qui porte déjà le nom et l'adresse de sa société, ne produisent
    pas un pied de page en double.
    """
    societe = getattr(surcu, 'societe', None) if surcu is not None else None
    couples = [
        (getattr(surcu, 'designation', ''), getattr(surcu, 'adresse', '')),
        (getattr(societe, 'libelle', ''), getattr(societe, 'adresse', '')),
    ]
    lignes, vues = [], set()
    for nom, adresse in couples:
        nom = (nom or '').strip()
        adresse = (adresse or '').strip()
        if not nom and not adresse:
            continue
        ligne = ' — '.join(partie for partie in (nom, adresse) if partie)
        if ligne in vues:
            continue
        vues.add(ligne)
        lignes.append(ligne)
    return lignes


def lignes_pied_legal(surcu):
    """Les coordonnées LÉGALES de la société, prêtes pour le pied de page.

    TÂCHE 121 — UN SEUL PIED POUR TOUS LES DOCUMENTS. Dès que la société porte
    ses coordonnées (adresse/ville, RCCM, Id. Nat, NIF, téléphone, courriel),
    tous les rapports impriment ce bloc, comme le certificat. Une ligne vide
    est omise ; un libellé déjà présent dans la valeur n'est pas doublé
    (« RCCM14-B-2299 » ne devient pas « RCCM RCCM14-B-2299 »).

    Rend `[]` si la société n'a AUCUNE coordonnée : l'appelant retombe alors
    sur l'ancien pied (succursale + société), et aucun document ne perd son
    identification.
    """
    societe = getattr(surcu, 'societe', None) if surcu is not None else None
    if societe is None:
        return []
    lignes = []
    ville = (getattr(societe, 'ville', '') or '').strip()
    adresse = (getattr(societe, 'adresse', '') or '').strip() or ville
    if adresse:
        lignes.append(adresse)
    legal = []
    for prefixe, valeur in (
            ('RCCM', getattr(societe, 'rccm', '')),
            ('Id. Nat:', getattr(societe, 'id_nat', '')),
            ('NIF:', getattr(societe, 'nif', ''))):
        valeur = (valeur or '').strip()
        if not valeur:
            continue
        if valeur.upper().startswith(prefixe.upper()):
            legal.append(valeur)
        else:
            legal.append('%s %s' % (prefixe, valeur))
    if legal:
        lignes.append('   '.join(legal))
    telephone = (getattr(societe, 'telephone', '') or '').strip()
    if telephone:
        lignes.append('Téléphone : %s' % telephone)
    email = (getattr(societe, 'email', '') or '').strip()
    if email:
        lignes.append('Courriel : %s' % email)
    return lignes


def dessiner_cachet(canvas, chemin, largeur, marge=1.5 * cm,
                    taille=TAILLE_CACHET, bas=BAS_CACHET):
    """Dessine le CACHET de la société dans le coin droit du pied de page.

    CONTENU DANS UN CARRÉ, `preserveAspectRatio` : un cachet rond, carré ou
    rectangulaire n'est jamais déformé ; il est réduit jusqu'à tenir, et
    `anchor='se'` fixe son coin inférieur droit au coin du carré — il ne
    déborde donc ni de la marge droite ni du bas de page.

    N'ÉCHOUE JAMAIS : sans image lisible, il ne se passe rien et le document
    s'imprime.
    """
    if not chemin:
        return False
    try:
        canvas.drawImage(chemin, largeur - marge - taille, bas,
                         width=taille, height=taille,
                         preserveAspectRatio=True, anchor='se', mask='auto')
        return True
    except Exception:
        return False


def dessiner_pied_de_page(canvas, surcu, largeur, bas=1.05 * cm, page=None,
                          mention=None, marge=1.5 * cm, avec_cachet=True):
    """LE PIED DE PAGE COMMUN À TOUS LES DOCUMENTS — centré, sur chaque page.

    Trois lignes au plus, de haut en bas : la succursale, la société, puis le nom
    du document et le numéro de page. LE NUMÉRO DE PAGE VIT ICI, plus dans le
    bandeau : c'est au pied que le lecteur le cherche, et le pied est le même sur
    tous les documents.

    `bas` : la ligne de base de la DERNIÈRE ligne, en points depuis le bas de la
    page. Les autres remontent au-dessus.

    `avec_cachet` : ajoute le CACHET OFFICIEL de la société (tâche 124) dans le
    coin droit. Le CERTIFICAT le désactive : il place son cachet dans sa zone
    de validation, à côté de la signature, et n'en veut pas deux. Les autres
    rapports le reçoivent sans rien changer à leur code.

    Une raison sociale longue est réduite jusqu'à tenir dans la largeur utile,
    jamais sous 6 points : un nom qui déborde de la page serait pire qu'un nom
    écrit petit.
    """
    from reportlab.lib import colors
    from reportlab.pdfbase.pdfmetrics import stringWidth

    # PRIORITÉ AU BLOC LÉGAL (tâche 121) : tous les rapports portent les mêmes
    # coordonnées que le certificat. Repli sur l'ancien pied si la société n'a
    # pas encore été renseignée.
    lignes = lignes_pied_legal(surcu) or identite_pied_de_page(surcu)
    queue = (mention or '').strip()
    if page:
        queue = f"{queue} — Page {page}" if queue else f"Page {page}"
    if queue:
        lignes.append(queue)
    cachet = cachet_de(surcu) if avec_cachet else None
    if not lignes and not cachet:
        return False

    taille = 8.0
    disponible = largeur - 2 * marge
    # LE CACHET OCCUPE LE COIN DROIT : on réserve SA largeur de part et d'autre
    # du texte centré, sinon une ligne longue passerait dessous. Sans cachet,
    # la largeur disponible est exactement celle d'avant.
    if cachet:
        disponible -= 2 * (TAILLE_CACHET + ECART_CACHET)
    for ligne in lignes:
        while taille > 6 and stringWidth(ligne, 'Helvetica', taille) > disponible:
            taille -= 0.5
    pas = taille * 1.45

    canvas.saveState()
    derniere = len(lignes) - 1
    y = bas + derniere * pas
    for i, ligne in enumerate(lignes):
        if i == derniere and queue:
            canvas.setFillColor(colors.HexColor('#6C757D'))
            canvas.setFont('Helvetica', taille - 0.5)
        else:
            canvas.setFillColor(colors.HexColor('#4A6FA5'))
            canvas.setFont('Helvetica', taille)
        canvas.drawCentredString(largeur / 2.0, y, ligne)
        y -= pas
    if cachet:
        # APRÈS le texte : le cachet est une marque apposée sur le document,
        # pas un fond sur lequel le texte flotterait.
        dessiner_cachet(canvas, cachet, largeur, marge=marge)
    canvas.restoreState()
    return True


def dessiner_logo(canvas, chemin, x=1.5 * cm, y=None, largeur=2.2 * cm,
                  hauteur=0.45 * cm):
    """Dessine le logo à `(x, y)`, en le contenant dans `largeur` × `hauteur`.

    `preserveAspectRatio` : un logo large et plat, un logo carré, un logo haut —
    tous tiennent dans la même case sans se déformer. `mask='auto'` rend la
    transparence des PNG.

    N'ÉCHOUE JAMAIS, et ne dit rien : sans chemin, sans fichier lisible, sans
    image valide, la fonction rend simplement la main et le document s'imprime.
    """
    if not chemin or y is None:
        return False
    try:
        canvas.drawImage(chemin, x, y, width=largeur, height=hauteur,
                         preserveAspectRatio=True, anchor='sw', mask='auto')
        return True
    except Exception:
        return False
