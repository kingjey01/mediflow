"""
Configuration de l'administration Django pour pointvente avec filtrage par Sirccussal
"""
from django.contrib import admin
from django.contrib.auth import get_user_model
from .models import Recettes, SessionNumero, SessionUser


class SirccussalAdminMixin:
    """
    Mixin pour filtrer automatiquement les données par Sirccussal dans l'admin
    """
    
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        
        # Si l'utilisateur est un super-utilisateur, il peut voir toutes les données
        if request.user.is_superuser and request.user.has_perm('pointvente.view_all_sirccussal_pointvente'):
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


@admin.register(Recettes)
class RecettesAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    list_display = ['article', 'pu', 'qte', 'pu2', 'qte2', 'pu3', 'qte3', 'sirccussal', 'user', 'created_at']
    list_filter = ['sirccussal', 'created_at', 'article__famille']
    search_fields = ['article__designation', 'article__article']
    readonly_fields = ['created_at', 'updated_at']
    
    fieldsets = (
        ('Article', {
            'fields': ('article',)
        }),
        ('Prix et Quantités - Emballage 1', {
            'fields': ('pu', 'embpu', 'qte')
        }),
        ('Prix et Quantités - Emballage 2', {
            'fields': ('pu2', 'embpu2', 'qte2')
        }),
        ('Prix et Quantités - Emballage 3', {
            'fields': ('pu3', 'embpu3', 'qte3')
        }),
        ('Système', {
            'fields': ('user', 'sirccussal', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )


@admin.register(SessionNumero)
class SessionNumeroAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    list_display = ['numero', 'txt', 'sirccussal', 'user', 'created_at']
    list_filter = ['sirccussal', 'created_at']
    search_fields = ['numero', 'txt']
    readonly_fields = ['created_at', 'updated_at']
    
    fieldsets = (
        ('Session', {
            'fields': ('numero', 'txt')
        }),
        ('Système', {
            'fields': ('user', 'sirccussal', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )


@admin.register(SessionUser)
class SessionUserAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    list_display = ['user', 'dateop', 'etat', 'sirccussal', 'created_at']
    list_filter = ['etat', 'dateop', 'sirccussal', 'created_at']
    search_fields = ['user__username', 'user__first_name', 'user__last_name']
    readonly_fields = ['created_at', 'updated_at']
    
    fieldsets = (
        ('Session Utilisateur', {
            'fields': ('dateop', 'etat')
        }),
        ('Système', {
            'fields': ('user', 'sirccussal', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )


# Configuration personnalisée pour l'admin
class PointVenteAdminConfig:
    """
    Configuration globale pour l'administration du Point de Vente
    """
    
    @staticmethod
    def customize_admin_site():
        """
        Personnaliser le site d'administration
        """
        admin.site.site_header = "Administration Point de Vente"
        admin.site.site_title = "Point de Vente Admin"
        admin.site.index_title = "Gestion du Point de Vente"
    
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
        
        def duplicate_recette(modeladmin, request, queryset):
            """Action pour dupliquer une recette"""
            for recette in queryset:
                recette.pk = None
                recette.save()
        
        duplicate_recette.short_description = "Dupliquer la recette"
        
        # Ajouter les actions aux admins
        RecettesAdmin.actions = [export_to_csv, duplicate_recette]
        SessionNumeroAdmin.actions = [export_to_csv]
        SessionUserAdmin.actions = [export_to_csv]


# Initialiser la configuration
PointVenteAdminConfig.customize_admin_site()
