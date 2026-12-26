# Modèles personnalisés mis à jour avec le système Sirccussal
# Ces modèles doivent être ajoutés à la fin du fichier gestionstock/models.py

from django.db import models
from django.contrib.auth import get_user_model
from parametrage.models import CustomUser, Flocation, Sirccussal


class SirccussalManager(models.Manager):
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
    
    # Manager par défaut
    objects = SirccussalManager()
    
    class Meta:
        abstract = True
    
    def save(self, *args, **kwargs):
        # Assigner automatiquement un utilisateur par défaut si aucun n'est défini
        if not self.user_id:
            try:
                # Essayer de récupérer le premier superutilisateur
                User = get_user_model()
                super_user = User.objects.filter(is_superuser=True).first()
                if super_user:
                    self.user = super_user
            except:
                pass
        
        # Assigner automatiquement le sirccussal de l'utilisateur si aucun n'est défini
        if not self.sirccussal_id and self.user and self.user.surcu:
            self.sirccussal = self.user.surcu
        
        super().save(*args, **kwargs)


# Modèles mis à jour avec le système Sirccussal

class LocationUser(TimespantedModelGestionStock):
    # Le champ user hérité sera utilisé pour l'utilisateur principal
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


class IncremaClient(TimespantedModelGestionStock):
    libelle = models.CharField(max_length=8, null=True, verbose_name="Libellé")
    
    class Meta:
        verbose_name = "Incréma Client"
        verbose_name_plural = "Incréma Clients"
        indexes = [
            models.Index(fields=['sirccussal', 'libelle']),
        ]
    
    def __str__(self):
        return f"{self.libelle} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"


class SommeInventaire(TimespantedModelGestionStock):
    location = models.ForeignKey(Flocation, on_delete=models.SET_NULL, null=True)
    famille = models.ForeignKey('Ffamilles', on_delete=models.SET_NULL, null=True, blank=True)
    periode = models.CharField(max_length=8, null=True, blank=True, verbose_name="Période")
    somme = models.FloatField(verbose_name="Somme")
    
    class Meta:
        verbose_name = "Somme Inventaire"
        verbose_name_plural = "Sommes Inventaires"
        indexes = [
            models.Index(fields=['sirccussal', 'location']),
            models.Index(fields=['sirccussal', 'famille']),
            models.Index(fields=['sirccussal', 'periode']),
        ]
    
    def __str__(self):
        return f"{self.location.location if self.location else 'N/A'} - {self.famille.designation if self.famille else 'N/A'} - {self.somme} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"


class TempoPrix(TimespantedModelGestionStock):
    # Le champ user hérité sera utilisé pour l'utilisateur principal
    article = models.ForeignKey('Farticle', on_delete=models.SET_NULL, null=True)
    emb1 = models.ForeignKey('Femballage', on_delete=models.SET_NULL, null=True)
    emb2 = models.ForeignKey('Femballage', related_name="emballaprix", on_delete=models.SET_NULL, null=True)
    prix1 = models.DecimalField(max_digits=20, decimal_places=2, default=0, verbose_name="Prix 1")
    prix2 = models.DecimalField(max_digits=20, decimal_places=2, default=0, verbose_name="Prix 2")
    etat = models.BooleanField(default=False, verbose_name="État")
    devise = models.CharField(max_length=10, verbose_name="Devise")
    dateop = models.DateField(verbose_name="Date opération")
    
    class Meta:
        verbose_name = "Tempo Prix"
        verbose_name_plural = "Tempo Prix"
        indexes = [
            models.Index(fields=['sirccussal', 'article']),
            models.Index(fields=['sirccussal', 'dateop']),
            models.Index(fields=['sirccussal', 'etat']),
        ]
    
    def __str__(self):
        return f"{self.user.username if self.user else 'N/A'} - {self.article.designation if self.article else 'N/A'} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"


class EtatBesoin(TimespantedModelGestionStock):
    location = models.ForeignKey(Flocation, on_delete=models.SET_NULL, null=True)
    article = models.ForeignKey('Farticle', on_delete=models.SET_NULL, null=True)
    emb1 = models.ForeignKey('Femballage', on_delete=models.SET_NULL, null=True)
    # Le champ user hérité sera utilisé pour l'utilisateur principal
    qte = models.FloatField(default=1, verbose_name="Quantité")
    qteliv = models.FloatField(default=1, verbose_name="Quantité livrée")
    code = models.CharField(max_length=20, verbose_name="Code")
    etat = models.BooleanField(default=False, verbose_name="État")
    dateop = models.DateField(auto_now_add=True, verbose_name="Date opération")
    pslg = models.CharField(max_length=50, null=True, verbose_name="PSLG")
    locationfour = models.ForeignKey(Flocation, on_delete=models.SET_NULL, related_name='location_fournisseur', null=True, verbose_name="Location fournisseur")
    
    class Meta:
        verbose_name = "État Besoin"
        verbose_name_plural = "États Besoins"
        indexes = [
            models.Index(fields=['sirccussal', 'location']),
            models.Index(fields=['sirccussal', 'article']),
            models.Index(fields=['sirccussal', 'etat']),
        ]
    
    def __str__(self):
        return f"Besoin {self.article.designation if self.article else 'N/A'} - {self.code} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"


class RecettesGestionStock(TimespantedModelGestionStock):
    libelle = models.CharField(max_length=50, null=True, verbose_name="Libellé")
    categorie = models.BooleanField(default=False, verbose_name="Catégorie")
    
    class Meta:
        verbose_name = "Recette Gestion Stock"
        verbose_name_plural = "Recettes Gestion Stock"
        indexes = [
            models.Index(fields=['sirccussal', 'libelle']),
            models.Index(fields=['sirccussal', 'categorie']),
        ]
    
    def __str__(self):
        return f"{self.libelle} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"


class DetailRecettes(TimespantedModelGestionStock):
    recettes = models.ForeignKey(RecettesGestionStock, on_delete=models.SET_NULL, null=True)
    produit = models.ForeignKey('Farticle', on_delete=models.SET_NULL, null=True)
    emballage = models.ForeignKey('Femballage', on_delete=models.SET_NULL, null=True)
    qte = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name="Quantité")
    pu = models.DecimalField(max_digits=4, decimal_places=2, default=0, verbose_name="Prix unitaire")
    
    class Meta:
        verbose_name = "Détail Recette"
        verbose_name_plural = "Détails Recettes"
        indexes = [
            models.Index(fields=['sirccussal', 'recettes']),
            models.Index(fields=['sirccussal', 'produit']),
        ]
    
    def __str__(self):
        return f"Détail {self.recettes.libelle if self.recettes else 'N/A'} - {self.produit.designation if self.produit else 'N/A'} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"


class PlatRecette(TimespantedModelGestionStock):
    plat = models.ForeignKey(RecettesGestionStock, related_name='platrecetteproduit', on_delete=models.PROTECT)
    recettes = models.ForeignKey(RecettesGestionStock, on_delete=models.PROTECT, blank=True, null=True)
    produit = models.ForeignKey('Farticle', on_delete=models.PROTECT, blank=True, null=True)
    emballage = models.ForeignKey('Femballage', on_delete=models.PROTECT, null=True)
    qte = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name="Quantité")
    pu = models.DecimalField(max_digits=4, decimal_places=2, default=0, verbose_name="Prix unitaire")
    obs = models.CharField(max_length=20, blank=True, null=True, verbose_name="Observations")
    
    class Meta:
        verbose_name = "Plat Recette"
        verbose_name_plural = "Plats Recettes"
        indexes = [
            models.Index(fields=['sirccussal', 'plat']),
            models.Index(fields=['sirccussal', 'produit']),
        ]
    
    def __str__(self):
        return f"Plat {self.plat.libelle if self.plat else 'N/A'} - {self.produit.designation if self.produit else 'N/A'} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"


# Mise à jour des permissions
class DroitGestionStock(models.Model):
    class Meta:
        permissions = (
            ('Produit', 'Onglet Produit'),
            ('Bon_Commande_Externe', 'Onglet Bon de Commande'),
            ('recettesfiche', 'Onglet Recettes création rec./Fiche Tech.'),
            ('recettesrapport', 'Rapport Vente Journalieres'),
            ('recettesrapportentree', 'Rapport Entrée Stock Article'),
            ('recettesrapportsys', 'Synthèse Vente'),
            ('view_recettestocksortie', 'Voir Article Facturation'),
            ('change_recettestocksortie', 'Modifier Article Facturation'),
            ('delete_recettestocksortie', 'Supprimer Article Facturation'),
            ('add_recettestocksortie', 'Ajouter Article Facturation'),
            ('stockmenu', 'Onglet Stock'),
            ('auditmenu', 'Onglet Audit'),
            ('rapportmenu', 'Onglet Rapport'),
            ('changelocation', 'Onglet Produit Change Location'),
            # Nouvelles permissions pour le système Sirccussal
            ('view_all_sirccussal_gestionstock', 'Voir toutes les succursales - Gestion Stock'),
            ('manage_sirccussal_gestionstock', 'Gérer les succursales - Gestion Stock'),
        )
