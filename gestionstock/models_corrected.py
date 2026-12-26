# This is an auto-generated Django model module.
# You'll have to do the following manually to clean this up:
#   * Rearrange models' order
#   * Make sure each model has one field with primary_key=True
#   * Make sure each ForeignKey has `on_delete` set to the desired behavior.
#   * Remove `managed = False` lines if you wish to allow Django to create, modify, and delete the table
# Feel free to rename the models, but don't rename db_table values or field names.


#relation article,classe,famille
#relation commdande( ajout champs userr),location,tiers
#relation detailcommande (ajout champs id),commande,article
from django.db import models
from parametrage.models import CustomUser,Flocation,CategorieArticle,TimespantedModel,Sirccussal
from django.contrib.auth import get_user_model

class SirccussalManagerGestionStock(models.Manager):
    """Manager personnalisé pour filtrer les données par Sirccussal"""
    
    def get_queryset(self):
        return super().get_queryset()
    
    def for_sirccussal(self, sirccussal):
        """Filtre les objets par Sirccussal"""
        return self.get_queryset().filter(sirccussal=sirccussal)
    
    def for_user_sirccussal(self, user):
        """Filtre les objets par le Sirccussal de l'utilisateur"""
        if user and user.surcu:
            return self.for_sirccussal(user.surcu)
        return self.get_queryset().none()


class TimespantedModelGestionStock(models.Model):
    """Modèle de base pour gestionstock avec système Sirccussal"""
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    user = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True)
    sirccussal = models.ForeignKey(Sirccussal, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Succursale")
    
    objects = SirccussalManagerGestionStock()
    
    class Meta:
        abstract = True
    
    def save(self, *args, **kwargs):
        if not self.user_id:
            try:
                User = get_user_model()
                super_user = User.objects.filter(is_superuser=True).first()
                if super_user:
                    self.user = super_user
            except:
                pass
        
        if not self.sirccussal_id and self.user and self.user.surcu:
            self.sirccussal = self.user.surcu
        
        super().save(*args, **kwargs)

class Femballage(models.Model):
    emballage = models.CharField("Code",db_column='EMBALLAGE', primary_key=True, max_length=4)  # Field name made lowercase.
    designation = models.CharField("Désignation",db_column='DESIGNATION', max_length=50, blank=True, null=True)  # Field name made lowercase.
    codesocie = models.CharField(db_column='CODESOCIE', max_length=3, blank=True, null=True)  # Field name made lowercase.
    flag = models.CharField(db_column='FLAG', max_length=1, blank=True, null=True)  # Field name made lowercase.

    def __str__(self):
        return self.designation
    class Meta:
        managed = True
        verbose_name="Unité"
        verbose_name_plural="Unités"
        db_table = 'FEMBALLAGE'

class Ftiers(TimespantedModelGestionStock):
    tiers = models.CharField(db_column='TIERS', primary_key=True, max_length=8)
    nature = models.CharField(db_column='NATURE', max_length=20, blank=True, null=True)
    nompostnom = models.CharField(db_column='NOMPOSTNOM', max_length=50, blank=True, null=True)
    raisonsoc = models.CharField(db_column='RAISONSOC', max_length=20, blank=True, null=True)
    idnational = models.CharField(db_column='IDNATIONAL', max_length=20, blank=True, null=True)
    adresse = models.CharField(db_column='ADRESSE', max_length=50, blank=True, null=True)
    typetiers = models.CharField(db_column='TYPETIERS', max_length=1, blank=True, null=True)
    origine = models.CharField(db_column='ORIGINE', max_length=25, blank=True, null=True)
    compte = models.CharField(db_column='COMPTE', max_length=16, blank=True, null=True)
    indinature = models.IntegerField(db_column='IndiNature', blank=True, null=True)
    codesocie = models.CharField(db_column='CODESOCIE', max_length=50, blank=True, null=True)
    ischeck = models.BooleanField(db_column='IsCheck', blank=True, null=True)

    def __str__(self):
        return f"{self.nompostnom or self.raisonsoc} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"

    class Meta:
        managed = True
        db_table = 'FTIERS'
        verbose_name = "Tiers"
        verbose_name_plural = "Tiers"
        indexes = [
            models.Index(fields=['sirccussal', 'nature']),
            models.Index(fields=['sirccussal', 'nompostnom']),
        ]

class Ffamilles(TimespantedModelGestionStock):
    famille = models.CharField("Code",db_column='FAMILLE',  primary_key=True ,max_length=4)
    designation = models.CharField("Désignation",db_column='DESIGNATION', max_length=50)
    flag = models.CharField(db_column='FLAG', max_length=1, blank=True, null=True)
    codesocie = models.CharField(db_column='CODESOCIE', max_length=3, blank=True, null=True)

    def __str__(self):
        return f"{self.designation} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"

    class Meta:
        managed = True
        verbose_name="Famille Produit"
        verbose_name_plural="Familles Produits"
        db_table = 'FFAMILLES'
        indexes = [
            models.Index(fields=['sirccussal', 'designation']),
        ]

class Fajustement(TimespantedModelGestionStock):
    ajustement = models.CharField(db_column='AJUSTEMENT', max_length=4, primary_key=True)
    designation = models.CharField(db_column='DESIGNATION', max_length=50, blank=True, null=True)
    mvt = models.CharField(db_column='MVT', max_length=1, blank=True, null=True)
    flag = models.CharField(db_column='FLAG', max_length=1, blank=True, null=True)
    pardefaut = models.CharField(db_column='PARDEFAUT', max_length=1, blank=True, null=True)

    def __str__(self):
        return f"{self.designation} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"

    class Meta:
        managed = True
        db_table = 'FAJUSTEMENT'
        verbose_name = "Ajustement"
        verbose_name_plural = "Ajustements"
        indexes = [
            models.Index(fields=['sirccussal', 'designation']),
        ]

class Fclasse(TimespantedModelGestionStock):
    classe = models.CharField(db_column='CLASSE',  primary_key=True,max_length=2)
    designation = models.CharField("Désignation",db_column='DESIGNATION', max_length=50)
    flag = models.CharField(db_column='FLAG', max_length=1, blank=True, null=True)
    codesocie = models.CharField(db_column='CODESOCIE', max_length=3, blank=True, null=True)

    def __str__(self):
        return f"{self.designation} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"

    class Meta:
        managed = True
        verbose_name="Classe Produit"
        verbose_name_plural="Classes Produits"
        db_table = 'FCLASSE'
        indexes = [
            models.Index(fields=['sirccussal', 'designation']),
        ]

class Farticle(TimespantedModelGestionStock):
    article = models.CharField(db_column='ARTICLE', primary_key=True, max_length=8)
    famille = models.ForeignKey(Ffamilles, on_delete=models.SET_NULL, null=True)
    classe = models.ForeignKey(Fclasse, on_delete=models.SET_NULL, null=True)
    numcompte = models.CharField(db_column='NUMCOMPTE', max_length=16, blank=True, null=True)
    partnumber = models.CharField(db_column='PARTNUMBER', max_length=100, blank=True, null=True)
    designation = models.CharField(db_column='DESIGNATION', max_length=50, blank=True, null=True)
    emballagea = models.CharField(db_column='EMBALLAGEA', max_length=14, blank=True, null=True)
    emballagee = models.ForeignKey(Femballage, on_delete=models.SET_NULL, null=True)
    emballageu = models.ForeignKey(Femballage,related_name="embalagearticle", on_delete=models.SET_NULL, null=True)
    libemballagea = models.CharField(db_column='LIBEMBALLAGEA', max_length=50, blank=True, null=True)
    libemballagee = models.CharField(db_column='LIBEMBALLAGEE', max_length=50, blank=True, null=True)
    libemballageu = models.CharField(db_column='LIBEMBALLAGEU', max_length=50, blank=True, null=True)
    quantitea = models.FloatField(db_column='QUANTITEA', blank=True, null=True)
    quantitee = models.FloatField(db_column='QUANTITEE', blank=True, null=True)
    quantiteu = models.FloatField(db_column='QUANTITEU', blank=True, null=True)
    specialite = models.BooleanField(db_column='SPECIALITE', blank=True, null=True)
    fournisseur = models.CharField(db_column='FOURNISSEUR', max_length=8, blank=True, null=True)
    nomfournisseur = models.CharField(db_column='NOMFOURNISSEUR', max_length=50, blank=True, null=True)
    coefficient = models.FloatField(db_column='COEFFICIENT', blank=True, null=True)
    old_prix_achat = models.FloatField(db_column='OLD_PRIX_ACHAT', blank=True, null=True)
    old_prix_vente = models.FloatField(db_column='OLD_PRIX_VENTE', blank=True, null=True)
    old_d_usd = models.FloatField(db_column='OLD_D_USD', blank=True, null=True)
    old_prix_ventecdf = models.FloatField(db_column='OLD_PRIX_VENTECDF', blank=True, null=True)
    old_d_cdf = models.FloatField(db_column='OLD_D_CDF', blank=True, null=True)
    prix_achat = models.FloatField(db_column='PRIX_ACHAT', blank=True, null=True)
    pa = models.FloatField(db_column='PA', blank=True, null=True)
    prix_vente = models.FloatField(db_column='PRIX_VENTE', blank=True, null=True)
    prix_vente_cdf = models.FloatField(db_column='PRIX_VENTE_CDF', blank=True, null=True)
    prix_moyen = models.FloatField(db_column='PRIX_MOYEN', blank=True, null=True)
    prixtot = models.FloatField(db_column='PRIXTOT', blank=True, null=True)
    flag = models.CharField(db_column='FLAG', max_length=1, blank=True, null=True)
    prixrevientgro = models.FloatField(db_column='PRIXREVIENTGRO', blank=True, null=True)
    prixachgro = models.FloatField(db_column='PRIXACHGRO', blank=True, null=True)
    codesocie = models.CharField(db_column='CODESOCIE', max_length=3, blank=True, null=True)
    qte_stock_minimal = models.FloatField(db_column='QTE_STOCK_MINIMAL', blank=True, null=True)
    prixvtegroscdf = models.FloatField(db_column='PRIXVTEGROSCDF', blank=True, null=True)
    prixvtedetcdf = models.FloatField(db_column='PRIXVTEDETCDF', blank=True, null=True)
    prixvtegrosusd = models.FloatField(db_column='PRIXVTEGROSUSD', blank=True, null=True)
    prixvtedetusd = models.FloatField(db_column='PRIXVTEDETUSD', blank=True, null=True)
    cpteach = models.CharField(db_column='CpteAch', max_length=15, blank=True, null=True)
    cptestock = models.CharField(db_column='CpteStock', max_length=15, blank=True, null=True)
    categorie = models.IntegerField(db_column='Categorie', blank=True, null=True)
    TYPEARTICLE = models.CharField(db_column='TYPEARTICLE', max_length=15, blank=True, null=True)
    LOCATION = models.ForeignKey(Flocation, on_delete=models.SET_NULL, null=True)

    def __str__(self):
        return f"{self.designation or self.article} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"

    class Meta:
        managed = True
        db_table = 'FARTICLE'
        verbose_name = "Article"
        verbose_name_plural = "Articles"
        indexes = [
            models.Index(fields=['sirccussal', 'famille']),
            models.Index(fields=['sirccussal', 'classe']),
            models.Index(fields=['sirccussal', 'designation']),
        ]

class Fmvts(TimespantedModelGestionStock):
    mvt = models.AutoField(db_column='MVT', primary_key=True)
    periode = models.CharField(db_column='PERIODE', max_length=15, blank=True, null=True)
    datemvt = models.CharField(db_column='DATEMVT', max_length=20, blank=True, null=True)
    ndatemvt = models.FloatField(db_column='NDATEMVT', blank=True, null=True)
    bordereau = models.CharField(db_column='BORDEREAU', max_length=25, blank=True, null=True)
    requisition = models.CharField(db_column='REQUISITION', max_length=25, blank=True, null=True)
    document = models.CharField(db_column='DOCUMENT', max_length=50, blank=True, null=True)
    reference = models.CharField(db_column='REFERENCE', max_length=25, blank=True, null=True)
    ajustement = models.ForeignKey(Fajustement, on_delete=models.SET_NULL, null=True)
    location = models.ForeignKey(Flocation, on_delete=models.SET_NULL, null=True)
    imputation = models.CharField(db_column='IMPUTATION', max_length=50, blank=True, null=True)
    tiers = models.ForeignKey(Ftiers, on_delete=models.SET_NULL, null=True)
    facture = models.CharField(db_column='FACTURE', max_length=25, blank=True, null=True)
    article = models.ForeignKey(Farticle, on_delete=models.SET_NULL, null=True)
    famille = models.CharField(db_column='FAMILLE', max_length=50, blank=True, null=True)
    classe = models.CharField(db_column='CLASSE', max_length=50, blank=True, null=True)
    designation = models.CharField(db_column='DESIGNATION', max_length=50, blank=True, null=True)
    emballage = models.ForeignKey(Femballage, on_delete=models.SET_NULL, null=True)
    quantite = models.FloatField(db_column='QUANTITE', blank=True, null=True)
    qte_entree = models.FloatField(db_column='QTE_ENTREE', blank=True, null=True)
    qte_sortie = models.FloatField(db_column='QTE_SORTIE', blank=True, null=True)
    qteunitaire = models.FloatField(db_column='QTEUNITAIRE', blank=True, null=True)
    qteunit_entree = models.FloatField(db_column='QTEUNIT_ENTREE', blank=True, null=True)
    qteunit_sortie = models.FloatField(db_column='QTEUNIT_SORTIE', blank=True, null=True)
    prix_achat = models.FloatField(db_column='PRIX_ACHAT', blank=True, null=True)
    pa = models.FloatField(db_column='PA', blank=True, null=True)
    prixachatgros = models.FloatField(db_column='PRIXACHATGROS', blank=True, null=True)
    prix_vente = models.FloatField(db_column='PRIX_VENTE', blank=True, null=True)
    prix_vente_reel = models.FloatField(db_column='PRIX_VENTE_REEL', blank=True, null=True)
    prix_total = models.FloatField(db_column='PRIX_TOTAL', blank=True, null=True)
    prix_base = models.FloatField(db_column='PRIX_BASE', blank=True, null=True)
    pvcdf = models.FloatField(db_column='PVCDF', blank=True, null=True)
    pvusd = models.FloatField(db_column='PVUSD', blank=True, null=True)
    devise = models.CharField(db_column='DEVISE', max_length=20, blank=True, null=True)
    txchange = models.FloatField(db_column='TXCHANGE', blank=True, null=True)
    description = models.CharField(db_column='DESCRIPTION', max_length=100, blank=True, null=True)
    flag = models.CharField(db_column='FLAG', max_length=1, blank=True, null=True)
    destination = models.CharField(db_column='DESTINATION', max_length=50, blank=True, null=True)
    txremise = models.FloatField(db_column='TXREMISE', blank=True, null=True)
    remise = models.FloatField(db_column='REMISE', blank=True, null=True)
    remisecdf = models.FloatField(db_column='REMISECDF', blank=True, null=True)
    txtaxe = models.FloatField(db_column='TXTAXE', blank=True, null=True)
    taxe = models.FloatField(db_column='TAXE', blank=True, null=True)
    taxecdf = models.FloatField(db_column='TAXECDF', blank=True, null=True)
    prixnet = models.FloatField(db_column='PrixNet', blank=True, null=True)
    prixnetcdf = models.FloatField(db_column='PrixNetCDF', blank=True, null=True)
    prixnetusd = models.FloatField(db_column='PrixNetUSD', blank=True, null=True)
    indrepare = models.IntegerField(db_column='INDREPARE', blank=True, null=True)
    indvalide = models.IntegerField(db_column='INDVALIDE', blank=True, null=True)
    codesocie = models.CharField(db_column='CODESOCIE', max_length=3, blank=True, null=True)
    prixvteunit = models.FloatField(db_column='PrixVteUnit', blank=True, null=True)
    prixvteunitusd = models.FloatField(db_column='PrixVteUnitUSD', blank=True, null=True)
    prixvteunitcdf = models.FloatField(db_column='PrixVteUnitCDF', blank=True, null=True)
    isused = models.BooleanField(db_column='IsUsed', blank=True, null=True)
    stckused = models.FloatField(db_column='StckUsed', blank=True, null=True)
    codeuser = models.CharField(db_column='CodeUser', max_length=10, blank=True, null=True)
    table = models.CharField(max_length=255, blank=True, null=True)
    serveur = models.CharField(max_length=255, blank=True, null=True)
    utilisateur = models.CharField(max_length=255, blank=True, null=True)

    def __str__(self):
        return f"Mvt {self.document} - {self.article.designation if self.article else ''} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"

    class Meta:
        unique_together = (('ndatemvt', 'document', 'article'),)
        db_table = 'FMVTS'
        verbose_name = "Mouvement de Stock"
        verbose_name_plural = "Mouvements de Stock"
        indexes = [
            models.Index(fields=['sirccussal', 'location']),
            models.Index(fields=['sirccussal', 'article']),
            models.Index(fields=['sirccussal', 'datemvt']),
        ]

# ... (le reste des modèles corrigés) ...

class LocationUser(TimespantedModelGestionStock):
    location = models.ForeignKey(Flocation, on_delete=models.SET_NULL, null=True)
    dateop = models.DateField(verbose_name="Date d'opération")
    
    class Meta:
        verbose_name = "Utilisateur Location"
        verbose_name_plural = "Utilisateurs Locations"
        indexes = [
            models.Index(fields=['sirccussal', 'location']),
            models.Index(fields=['sirccussal', 'dateop']),
        ]

    def __str__(self):
        return f"{self.user.username if self.user else 'N/A'} - {self.location.designation if self.location else 'N/A'} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"


class DelaiInventaire(TimespantedModelGestionStock):
    location = models.ForeignKey(Flocation, on_delete=models.SET_NULL, null=True)
    datefinop = models.DateField(verbose_name="Date fin opération")
    periode = models.CharField(max_length=8, verbose_name="Période")
    
    class Meta:
        verbose_name = "Délai Inventaire"
        verbose_name_plural = "Délais Inventaires"
        indexes = [
            models.Index(fields=['sirccussal', 'location']),
            models.Index(fields=['sirccussal', 'periode']),
        ]
    
    def __str__(self):
        return f"Inventaire {self.location.designation if self.location else 'N/A'} - {self.periode} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"

# ... (et ainsi de suite pour tous les autres modèles) ...

