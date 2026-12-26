from django.contrib.auth.models import User, AbstractUser
from django.db import models

# Create your models here.
class TimespantedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract=True

class CategorieArticle(TimespantedModel):
    libelle = models.CharField(max_length=200,null=True)

class Paramet(models.Model):
    codesocie = models.CharField("Code",db_column='CODESOCIE', primary_key=True, max_length=3)  # Field name made lowercase.
    libelle = models.CharField(db_column='LIBELLE', max_length=50, blank=True, null=True)  # Field name made lowercase.
    adresse = models.CharField(db_column='ADRESSE', max_length=50, blank=True, null=True)  # Field name made lowercase.
    cdpostal = models.CharField("RCCM",db_column='CDPOSTAL', max_length=50, blank=True, null=True)  # Field name made lowercase.
    telephone = models.CharField("Id Nat",db_column='TELEPHONE', max_length=50, blank=True, null=True)  # Field name made lowercase.
    fax = models.CharField("Téléphone",db_column='FAX', max_length=50, blank=True, null=True)  # Field name made lowercase.
    ville = models.CharField(db_column='VILLE', max_length=50, blank=True, null=True)  # Field name made lowercase.
    pays = models.CharField(db_column='PAYS', max_length=12, blank=True, null=True)  # Field name made lowercase.
    cddevise = models.CharField(db_column='CDDEVISE', max_length=3, blank=True, null=True)  # Field name made lowercase.
    debutperiode = models.TextField(db_column='DEBUTPERIODE', blank=True, null=True)  # Field name made lowercase.
    finperiode = models.TextField(db_column='FINPERIODE', blank=True, null=True)  # Field name made lowercase.

    def __str__(self):
        return self.libelle
    class Meta:
        managed = True
        verbose_name="Socièté"
        verbose_name_plural="Sociètés"
        db_table = 'PARAMET'



Sexe = (
    ("F","Feminin"),
    ("M","Masculin")
    )
categorie=(
    ('D', 'Depôt'),
    ('M', 'Magasin'),
    ('A', 'Agent'),
    ('E', 'Externe'),
    ('P', 'PHARMACIE')


)


#CPTETAXE=txemb1
#CPTETAXEV=txemb2
#CPTECHF=txemb3

class Flocation(models.Model):
    location = models.CharField(db_column='LOCATION', primary_key=True, max_length=50)  # Field name made lowercase.
    designation = models.CharField(db_column='DESIGNATION', max_length=50, blank=True, null=True)  # Field name made lowercase.
    adresse = models.CharField(db_column='ADRESSE', max_length=50, blank=True, null=True)  # Field name made lowercase.
    dateinventaire = models.CharField(db_column='DATEINVENTAIRE', max_length=15, blank=True, null=True)  # Field name made lowercase.
    periode = models.CharField('RCCM',db_column='PERIODE', max_length=25, blank=True, null=True)  # Field name made lowercase.
    imputation1 = models.CharField("Caisse CDF",db_column='IMPUTATION1', max_length=16, blank=True, null=True)  # Field name made lowercase.
    imputation2 = models.CharField("Caisse USD",db_column='IMPUTATION2', max_length=16, blank=True, null=True)  # Field name made lowercase.
    dernierecloture = models.CharField('numero',db_column='DERNIERECLOTURE', max_length=15, blank=True, null=True)  # Field name made lowercase.
    datejour = models.CharField(db_column='DATEJOUR', max_length=15, blank=True, null=True)  # Field name made lowercase.
    inactivite = models.SmallIntegerField(db_column='INACTIVITE', blank=True, null=True)  # Field name made lowercase.
    majstock = models.BooleanField(db_column='MAJSTOCK', blank=True, null=True)  # Field name made lowercase.
    txchange = models.FloatField(db_column='TXCHANGE', blank=True, null=True)  # Field name made lowercase.
    ctrfac = models.FloatField("N° Facture",db_column='CTRFAC', blank=True, null=True)  # Field name made lowercase.
    dateinvetactuel = models.CharField(db_column='DATEINVETACTUEL', max_length=15, blank=True, null=True)  # Field name made lowercase.
    cloture = models.BooleanField(db_column='CLOTURE', blank=True, null=True)  # Field name made lowercase.
    typelocation = models.CharField("Catégorie",db_column='TYPELOCATION',choices=categorie ,max_length=1, default='M')  # Field name made lowercase.
    codesocie = models.CharField(db_column='CODESOCIE', max_length=3, blank=True, null=True)  # Field name made lowercase.
    flag = models.BooleanField("Dépôt central ?",db_column='FLAG', max_length=1, blank=True, null=True)  # Field name made lowercase.
    indinventaire = models.CharField(db_column='INDINVENTAIRE', max_length=10, blank=True, null=True)  # Field name made lowercase.
    dernierecloturav = models.CharField(db_column='DERNIERECLOTURAV', max_length=15, blank=True, null=True)  # Field name made lowercase.
    ctrach = models.IntegerField(db_column='CTRACH', blank=True, null=True)  # Field name made lowercase.
    ctrtransf = models.IntegerField(db_column='CTRTRANSF', blank=True, null=True)  # Field name made lowercase.
    ctrajust = models.IntegerField(db_column='CTRAJUST', blank=True, null=True)  # Field name made lowercase.
    ctrrecu = models.IntegerField(db_column='CTRRECU', blank=True, null=True)  # Field name made lowercase.
    strpapier = models.CharField(db_column='STRPAPIER', max_length=2, blank=True, null=True)  # Field name made lowercase.
    cpteclient = models.CharField(db_column='CPTECLIENT', max_length=16, blank=True, null=True)  # Field name made lowercase.
    cptetaxe = models.CharField('Pourc.Emb1',db_column='CPTETAXE', max_length=16, blank=True, null=True)  # Field name made lowercase.
    cptetaxev = models.CharField('Pourc.Emb2',db_column='CPTETAXEV', max_length=16, blank=True, null=True)  # Field name made lowercase.
    cptechf = models.CharField('Pourc.Emb3',db_column='CPTECHF', max_length=16, blank=True, null=True)  # Field name made lowercase.
    estcpte = models.BooleanField(db_column='ESTCPTE', blank=True, null=True)  # Field name made lowercase.
    articauto = models.BooleanField(db_column='ARTICAUTO', blank=True, null=True)  # Field name made lowercase.
    ctrart = models.IntegerField(db_column='CTRART', blank=True, null=True)  # Field name made lowercase.
    prixunik = models.BooleanField(db_column='PRIXUNIK', blank=True, null=True)  # Field name made lowercase.


    def __str__(self):

        return self.designation

    class Meta:
        managed = True
        # « Magasin » ne décrivait qu'UN des deux usages de cette table, et c'est
        # le moins fréquent : elle porte aussi les POSTES de travail (MEDECIN,
        # INFIRMIER, AFFECTATION…), dont le libellé est le nom AFFICHÉ partout.
        # Introuvable sous l'étiquette « Magasin », on ne pouvait pas renommer un
        # poste sans fouiller l'admin à l'aveugle.
        verbose_name="Poste de travail / Emplacement"
        verbose_name_plural="Postes de travail et Emplacements"
        db_table = 'FLOCATION'


class Sirccussal(TimespantedModel):
    lib =  models.CharField(max_length=50, null=True, blank=True)
    designation =  models.CharField(max_length=50, null=True, blank=True)
    adresse = models.CharField(max_length=250, null=True, blank=True)
    # SOCIÉTÉ de rattachement : c'est ELLE qui porte les catalogues métier
    # (examens, étapes de consultation, services de soins, catégories de
    # malades), et non la succursale prise isolément.
    #
    # Le niveau s'ajoute AU-DESSUS, sans toucher à l'architecture existante :
    # tous les catalogues portent déjà `sirccussal` (hérité de
    # `TimespantedModel`), donc `catalogue.sirccussal.societe` suffit à les
    # cloisonner. Deux sites d'une même société partagent ainsi le même
    # catalogue SANS qu'aucune copie ne soit faite par site.
    #
    # Référence par CHAÎNE, et nullable à dessein : `gestionstock.models`
    # importe déjà ce module (CustomUser, Flocation…), une référence directe
    # créerait un import circulaire. Nullable parce que les succursales
    # antérieures n'ont pas encore de société — le filtrage retombe alors sur
    # la seule succursale (voir `succursales_accessibles`).
    societe = models.ForeignKey('gestionstock.Societe', on_delete=models.SET_NULL,
                                null=True, blank=True, related_name='succursales',
                                verbose_name="Société")
    # QUOTA DE RENDEZ-VOUS PAR DÉFAUT (système de rendez-vous). Le quota
    # spécifique d'un praticien vit sur `Medecin.daily_quota`. Une valeur 0 sur
    # cette fiche signifie « utiliser le quota de la succursale » : la règle est
    # donc héritée, jamais codée en dur, et modifiable depuis l'admin sans
    # intervention technique.
    quota_rendez_vous_defaut = models.PositiveIntegerField(
        default=20, verbose_name="Quota de rendez-vous par défaut",
        help_text="Nombre maximal de rendez-vous par médecin et par jour "
                  "lorsque le médecin n'a pas de quota propre.")

    class Meta:
        verbose_name = "Succursale"
        verbose_name_plural = "Succursales"

    def __str__(self):

        return self.designation


def succursales_de(succursale):
    """Succursales dont `succursale` voit les catalogues métier.

    SOURCE DE VÉRITÉ UNIQUE du cloisonnement des catalogues — examens, étapes de
    consultation, services de soins, catégories de malades. Toutes les listes
    passent par ici, pour qu'aucun écran ne réponde autrement qu'un autre.

    La règle : c'est la SOCIÉTÉ qui décide. Un examen créé pour une société est
    donc disponible dans TOUS ses sites, sans copie par site — c'est exactement
    ce que demande le cloisonnement métier, et cela évite les doublons
    Site A / Site B.

    REPLI, et c'est lui qui rend le déploiement sûr : tant qu'aucune société
    n'est renseignée sur la succursale, on retombe sur CETTE SEULE succursale —
    c'est-à-dire le comportement d'avant. Déployer le code avant de renseigner
    les sociétés ne peut donc rien vider à l'écran ; la règle société s'active
    d'elle-même dès qu'une société est rattachée.
    """
    if succursale is None:
        return Sirccussal.objects.none()
    if succursale.societe_id:
        return Sirccussal.objects.filter(societe_id=succursale.societe_id)
    return Sirccussal.objects.filter(pk=succursale.pk)


def succursales_accessibles(user):
    """Succursales dont `user` voit les catalogues métier.

    Utilisateur SANS succursale : queryset vide, comme `for_user_sirccussal`.
    Élargir la visibilité serait le mauvais réflexe : un compte mal rattaché ne
    doit pas voir les catalogues de tout le monde.
    """
    return succursales_de(getattr(user, 'surcu', None))


def filtrer_par_societe(qs, user):
    """Restreint un queryset de CATALOGUE au périmètre métier de `user`.

    S'applique à tout modèle portant `sirccussal` (hérité de
    `TimespantedModel`) : `Examens`, `TypeExamen`, `EtapeConsultation`,
    `ServiceSoin`, `CategorieMalade`…

    Le filtre passe par `sirccussal__in` et non par une jointure
    `sirccussal__societe` : les index existants sur `sirccussal` restent
    utilisés, et le repli sur une seule succursale s'exprime sans condition
    supplémentaire.
    """
    if user is None or not getattr(user, 'is_authenticated', False):
        return qs.none()
    return qs.filter(sirccussal__in=succursales_accessibles(user))


def filtrer_par_societe_de(qs, succursale):
    """Variante pour un OBJET qui porte sa propre succursale.

    Une consultation, par exemple : c'est SA succursale qui détermine les étapes
    de son workflow, et non celle de l'utilisateur qui la regarde — un
    superutilisateur n'a pas de succursale, et une consultation reste attachée à
    la sienne quel que soit celui qui l'ouvre.
    """
    if succursale is None:
        return qs
    return qs.filter(sirccussal__in=succursales_de(succursale))


class CustomUser(AbstractUser):
    
    surcu = models.ForeignKey(Sirccussal, on_delete=models.SET_NULL,null=True,blank=True)
    sexe = models.CharField(choices=Sexe, max_length=255)
    matricule = models.CharField(max_length=255, null=True, blank=True)
    telephone = models.CharField(max_length=16, null=True, blank=True)
    adresse = models.CharField(max_length=255, null=True, blank=True)

    affectation = models.ManyToManyField(Flocation,null=True, blank=True)

    # STAFF GLOBAL (tâche 91) — un compte central de poste, qui traite les
    # demandes de TOUTES les succursales de SA SOCIÉTÉ.
    #
    # NOMMÉ `is_global` ET NON `global` : `global` est un mot RÉSERVÉ de Python,
    # et `user.global` ne compile pas. Le libellé affiché, lui, reste « Staff
    # global ».
    #
    # CE N'EST PAS `is_staff`, ET C'EST DÉLIBÉRÉ : `is_staff` ouvre l'interface
    # d'administration Django. Lier la portée métier à ce drapeau donnerait
    # l'administration à quiconque doit seulement voir les examens de sa société.
    # Deux questions différentes, deux champs différents.
    #
    # SANS EFFET EN DEHORS des postes Laboratoire et Imagerie : la portée
    # élargie ne s'applique que là (voir `_filtrer_succursale_examens`), et le
    # filtrage des médecins n'est pas touché.
    is_global = models.BooleanField(
        default=False, verbose_name="Staff global",
        help_text="Compte central : voit les examens de toutes les succursales "
                  "de sa société (postes Laboratoire et Imagerie uniquement).")

    @property
    def nom_affiche(self):
        """Le nom à AFFICHER pour cette personne — voir `nom_affiche_de`."""
        return nom_affiche_de(self.first_name, self.username)


def nom_affiche_de(first_name, username):
    """Le nom à AFFICHER : le PRÉNOM de la personne, sinon son identifiant.

    SOURCE DE VÉRITÉ UNIQUE de cette règle (tâche 61). L'application montrait le
    `username` — un identifiant de connexion, pas un nom : « t_m », « inf_own2 »,
    « prod_admin ». Les écrans et les rapports doivent dire QUI a fait l'acte, et
    c'est le prénom qui le dit.

    LE REPLI N'EST PAS UN DÉTAIL : 16 des 30 comptes n'ont pas de prénom
    enregistré. Sans lui, ces écrans n'afficheraient RIEN — un vide serait pire
    qu'un identifiant. On ne devine jamais un prénom : on affiche ce qu'on a, et
    l'identifiant seulement à défaut.

    Écrite AUSSI comme FONCTION, et pas seulement comme propriété : certaines
    listes sont construites en `.values()` et ne portent pas d'objet
    utilisateur — elles n'ont que les deux champs. La règle reste ainsi la même
    des deux côtés, et il n'y a pas deux façons de composer un nom.
    """
    return (first_name or '').strip() or (username or '')


# class CategorieProduit(TimespantedModel):
#     libelle = models.CharField(max_length=255)
#     created_by = models.ForeignKey(CustomUser, editable=False,on_delete=models.SET_NULL, null=True, blank=True)
#
#     def __str__(self):
#         return self.libelle
#
#
#
# class Produit(TimespantedModel):
#     libelle = models.CharField(max_length=255)
#     prix = models.DecimalField(max_digits=8, decimal_places=2)
#     image=models.ImageField(upload_to='uploads/%Y/%m/%d/')
#     categorie= models.ForeignKey(CategorieProduit, on_delete=models.SET_NULL, null=True)
#     created_by = models.ForeignKey(CustomUser, editable=False,on_delete=models.SET_NULL, null=True, blank=True)
#
# class Client(TimespantedModel):
#     nom = models.CharField(max_length=50)
#     telephone = models.CharField(max_length=50)
#     adresse = models.CharField(max_length=50)
#     created_by = models.ForeignKey(CustomUser, editable=False, on_delete=models.SET_NULL,null=True, blank=True)
#
#
# class Societe(TimespantedModel):
#     nom = models.CharField(max_length=100)
#     sigle = models.CharField(max_length=15)
#     adresse = models.CharField(max_length=100)
#     telephone = models.CharField(max_length=100)
#     idetat = models.CharField(max_length=255)
#     email = models.EmailField(max_length=100)


class Droit(models.Model):
    class Meta:
        permissions = (
            # ('cuisine', 'Acceuil Cuisine'),
            # ('serveur', 'Operation Sur le serveur'),

        )