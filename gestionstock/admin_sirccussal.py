"""
Configuration de l'administration Django pour gestionstock avec filtrage par Sirccussal
"""
from django.contrib import admin
from django.contrib.auth import get_user_model
from .models import (
    LocationUser, DelaiInventaire, IncremaClient, SommeInventaire, 
    TempoPrix, etatbesoin, RecettesGestionStock, DetailRecettes, PlatRecette
)


class SirccussalAdminMixin:
    """
    Mixin pour filtrer automatiquement les données par Sirccussal dans l'admin
    """
    
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        
        # Si l'utilisateur est un super-utilisateur, il peut voir toutes les données
        if request.user.is_superuser and request.user.has_perm('gestionstock.view_all_sirccussal_gestionstock'):
            return qs
        
        # Sinon, filtrer par le Sirccussal de l'utilisateur
        if request.user.surcu:
            return qs.filter(sirccussal=request.user.surcu)
        
        # Si l'utilisateur n'a pas de Sirccussal assigné, ne rien afficher
        return qs.none()
    
    def save_model(self, request, obj, form, change):
        # Assigner automatiquement l'utilisateur et le Sirccussal si ce n'est pas déjà fait
        if not obj.user_id:
            obj.user = request.user
        
        if not obj.sirccussal_id and request.user.surcu:
            obj.sirccussal = request.user.surcu
        
        super().save_model(request, obj, form, change)
    
    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """
        Filtrer les choix des clés étrangères par Sirccussal
        """
        if db_field.name == "sirccussal" and not request.user.is_superuser:
            # Les utilisateurs non-super ne peuvent choisir que leur propre Sirccussal
            if request.user.surcu:
                kwargs["queryset"] = db_field.remote_field.model.objects.filter(id=request.user.surcu.id)
            else:
                kwargs["queryset"] = db_field.remote_field.model.objects.none()
        
        # Filtrer les autres relations par Sirccussal
        elif hasattr(db_field.remote_field.model, 'sirccussal'):
            if not request.user.is_superuser and request.user.surcu:
                kwargs["queryset"] = db_field.remote_field.model.objects.filter(sirccussal=request.user.surcu)
        
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


@admin.register(LocationUser)
class LocationUserAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    list_display = ['user', 'location', 'dateop', 'sirccussal', 'created_at']
    list_filter = ['location', 'dateop', 'sirccussal', 'created_at']
    search_fields = ['user__username', 'location__designation']
    readonly_fields = ['created_at', 'updated_at']
    
    fieldsets = (
        ('Attribution', {
            'fields': ('location', 'dateop')
        }),
        ('Système', {
            'fields': ('user', 'sirccussal', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )


@admin.register(DelaiInventaire)
class DelaiInventaireAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    list_display = ['location', 'periode', 'datefinop', 'sirccussal', 'created_at']
    list_filter = ['location', 'periode', 'datefinop', 'sirccussal']
    search_fields = ['location__designation', 'periode']
    readonly_fields = ['created_at', 'updated_at']
    
    fieldsets = (
        ('Inventaire', {
            'fields': ('location', 'periode', 'datefinop')
        }),
        ('Système', {
            'fields': ('user', 'sirccussal', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )


@admin.register(IncremaClient)
class IncremaClientAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    list_display = ['libelle', 'sirccussal', 'user', 'created_at']
    list_filter = ['sirccussal', 'created_at']
    search_fields = ['libelle']
    readonly_fields = ['created_at', 'updated_at']


@admin.register(SommeInventaire)
class SommeInventaireAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    list_display = ['location', 'famille', 'periode', 'somme', 'sirccussal', 'created_at']
    list_filter = ['location', 'famille', 'periode', 'sirccussal']
    search_fields = ['location__designation', 'famille__designation', 'periode']
    readonly_fields = ['created_at', 'updated_at']
    
    fieldsets = (
        ('Inventaire', {
            'fields': ('location', 'famille', 'periode', 'somme')
        }),
        ('Système', {
            'fields': ('user', 'sirccussal', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )


@admin.register(TempoPrix)
class TempoPrixAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    list_display = ['article', 'emb1', 'emb2', 'prix1', 'prix2', 'etat', 'devise', 'dateop', 'sirccussal']
    list_filter = ['etat', 'devise', 'dateop', 'sirccussal']
    search_fields = ['article__designation', 'user__username']
    readonly_fields = ['created_at', 'updated_at']
    
    fieldsets = (
        ('Article', {
            'fields': ('article', 'emb1', 'emb2')
        }),
        ('Prix', {
            'fields': ('prix1', 'prix2', 'devise', 'etat', 'dateop')
        }),
        ('Système', {
            'fields': ('user', 'sirccussal', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )


@admin.register(etatbesoin)
class EtatBesoinAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    list_display = ['article', 'location', 'code', 'qte', 'qteliv', 'etat', 'dateop', 'sirccussal']
    list_filter = ['etat', 'location', 'dateop', 'sirccussal']
    search_fields = ['article__designation', 'code', 'pslg']
    readonly_fields = ['created_at', 'updated_at', 'dateop']
    
    fieldsets = (
        ('Besoin', {
            'fields': ('location', 'article', 'emb1', 'code')
        }),
        ('Quantités', {
            'fields': ('qte', 'qteliv', 'etat')
        }),
        ('Détails', {
            'fields': ('pslg', 'locationfour', 'dateop')
        }),
        ('Système', {
            'fields': ('user', 'sirccussal', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )


@admin.register(RecettesGestionStock)
class RecettesGestionStockAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    list_display = ['libelle', 'categorie', 'sirccussal', 'user', 'created_at']
    list_filter = ['categorie', 'sirccussal', 'created_at']
    search_fields = ['libelle']
    readonly_fields = ['created_at', 'updated_at']
    
    fieldsets = (
        ('Recette', {
            'fields': ('libelle', 'categorie')
        }),
        ('Système', {
            'fields': ('user', 'sirccussal', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )


@admin.register(DetailRecettes)
class DetailRecettesAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    list_display = ['recettes', 'produit', 'emballage', 'qte', 'pu', 'sirccussal', 'created_at']
    list_filter = ['recettes', 'sirccussal', 'created_at']
    search_fields = ['recettes__libelle', 'produit__designation']
    readonly_fields = ['created_at', 'updated_at']
    
    fieldsets = (
        ('Détail', {
            'fields': ('recettes', 'produit', 'emballage', 'qte', 'pu')
        }),
        ('Système', {
            'fields': ('user', 'sirccussal', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )


@admin.register(PlatRecette)
class PlatRecetteAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    list_display = ['plat', 'recettes', 'produit', 'emballage', 'qte', 'pu', 'obs', 'sirccussal']
    list_filter = ['plat', 'sirccussal', 'created_at']
    search_fields = ['plat__libelle', 'produit__designation', 'obs']
    readonly_fields = ['created_at', 'updated_at']
    
    fieldsets = (
        ('Plat Recette', {
            'fields': ('plat', 'recettes', 'produit', 'emballage')
        }),
        ('Détails', {
            'fields': ('qte', 'pu', 'obs')
        }),
        ('Système', {
            'fields': ('user', 'sirccussal', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )


# Configuration personnalisée pour l'admin
class GestionStockAdminConfig:
    """
    Configuration globale pour l'administration de la Gestion hospitalière
    """
    
    @staticmethod
    def customize_admin_site():
        """
        Personnaliser le site d'administration
        """
        admin.site.site_header = "Administration Gestion hospitalière"
        admin.site.site_title = "Gestion hospitalière Admin"
        admin.site.index_title = "Gestion du Stock"
    
    @staticmethod
    def add_custom_actions():
        """
        Ajouter des actions personnalisées
        """
        def export_to_csv(modeladmin, request, queryset):
            """Action pour exporter les données en CSV"""
            # Implémentation de l'export CSV
            pass
        
        export_to_csv.short_description = "Exporter en CSV"
        
        def valider_besoins(modeladmin, request, queryset):
            """Action pour valider les besoins"""
            queryset.update(etat=True)
        
        valider_besoins.short_description = "Valider les besoins sélectionnés"
        
        def dupliquer_recette(modeladmin, request, queryset):
            """Action pour dupliquer une recette"""
            for recette in queryset:
                recette.pk = None
                recette.save()
        
        dupliquer_recette.short_description = "Dupliquer la recette"
        
        # Ajouter les actions aux admins appropriés
        EtatBesoinAdmin.actions = [export_to_csv, valider_besoins]
        RecettesGestionStockAdmin.actions = [export_to_csv, dupliquer_recette]
        TempoPrixAdmin.actions = [export_to_csv]


# Initialiser la configuration
GestionStockAdminConfig.customize_admin_site()
