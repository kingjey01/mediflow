"""
Configuration de l'administration Django avec filtrage par Sirccussal
"""
from django.contrib import admin
from django.contrib.auth import get_user_model
from .models import Patient, Medecin, Consultation, Transfert, Diagnostique, TypeExamen, CategorieExamen, CategorieTypeExamen, CategorieDemande, Examens, ExamEffectuez, ResultatPatient, ReservationConsultation, RendezVous


class SirccussalAdminMixin:
    """
    Mixin pour filtrer automatiquement les données par Sirccussal dans l'admin
    """
    
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        
        # Si l'utilisateur est un super-utilisateur, il peut voir toutes les données
        if request.user.is_superuser and request.user.has_perm('CentreMedical.view_all_sirccussal'):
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


@admin.register(Patient)
class PatientAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    list_display = ['nom', 'sexe', 'telephone', 'sirccussal', 'user', 'created_at']
    list_filter = ['sexe', 'etat_civil', 'sirccussal', 'created_at']
    search_fields = ['nom', 'telephone', 'email']
    readonly_fields = ['created_at', 'updated_at']
    
    fieldsets = (
        ('Informations personnelles', {
            'fields': ('nom', 'sexe', 'date_nais', 'etat_civil', 'telephone', 'email')
        }),
        ('Informations médicales', {
            'fields': ('taille', 'adresse')
        }),
        ('Système', {
            'fields': ('user', 'sirccussal', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )


@admin.register(Medecin)
class MedecinAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    list_display = ['Nom', 'Specialite', 'grade', 'fonction', 'statue', 'sirccussal', 'created_at']
    list_filter = ['Specialite', 'grade', 'statue', 'sirccussal', 'created_at']
    search_fields = ['Nom', 'Specialite', 'fonction']
    readonly_fields = ['created_at', 'updated_at']
    
    fieldsets = (
        ('Informations professionnelles', {
            'fields': ('Nom', 'Specialite', 'grade', 'fonction', 'statue')
        }),
        ('Capacité et rendez-vous', {
            'fields': ('daily_quota', 'work_hours_start', 'work_hours_end',
                       'work_days'),
            'description': "Le quota journalier du médecin s'applique aux "
                           "rendez-vous. Une valeur 0 utilise le quota par "
                           "défaut de la succursale."
        }),
        ('Système', {
            'fields': ('user', 'sirccussal', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )


@admin.register(RendezVous)
class RendezVousAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    list_display = ('date_rdv', 'heure_rdv', 'patient', 'medecin',
                    'statut', 'sirccussal', 'created_at')
    list_filter = ('statut', 'date_rdv', 'medecin', 'sirccussal')
    search_fields = ('patient__nom', 'motif', 'medecin__Nom')
    readonly_fields = ('created_at', 'updated_at')
    raw_id_fields = ('patient', 'consultation', 'medecin', 'etape')


@admin.register(Consultation)
class ConsultationAdmin(SirccussalAdminMixin, admin.ModelAdmin):    list_display = ['numeFiche', 'patient', 'medecin', 'temperature', 'tention', 'sirccussal', 'created_at']
    list_filter = ['medecin', 'sirccussal', 'created_at']
    search_fields = ['numeFiche', 'patient__nom', 'medecin__Nom']
    readonly_fields = ['created_at', 'updated_at']
    
    fieldsets = (
        ('Consultation', {
            'fields': ('numeFiche', 'patient', 'medecin')
        }),
        ('Mesures vitales', {
            'fields': ('temperature', 'tention', 'poids')
        }),
        ('Système', {
            'fields': ('user', 'sirccussal', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )


@admin.register(Transfert)
class TransfertAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    list_display = ['consult', 'medecin', 'motif', 'sirccussal', 'created_at']
    list_filter = ['medecin', 'sirccussal', 'created_at']
    search_fields = ['motif', 'comment', 'consult__patient__nom']
    readonly_fields = ['created_at', 'updated_at']


@admin.register(Diagnostique)
class DiagnostiqueAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    list_display = ['patient', 'consultation', 'sirccussal', 'created_at']
    list_filter = ['sirccussal', 'created_at']
    search_fields = ['patient__nom', 'diagnostique']
    readonly_fields = ['created_at', 'updated_at']
    
    fieldsets = (
        ('Diagnostic', {
            'fields': ('patient', 'consultation', 'diagnostique')
        }),
        ('Système', {
            'fields': ('user', 'sirccussal', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )


@admin.register(TypeExamen)
class TypeExamenAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    # `categorie_type` ET `famille` SONT EXPOSÉS (tâches 107 et 108) : le
    # référentiel se gère aussi depuis l'admin, et une colonne absente y
    # obligerait à ouvrir chaque fiche pour savoir comment le type est classé.
    list_display = ['designation', 'famille', 'categorie_type', 'prix',
                    'sirccussal', 'created_at']
    list_filter = ['sirccussal', 'famille', 'categorie_type', 'created_at']
    search_fields = ['designation']
    readonly_fields = ['created_at', 'updated_at']


@admin.register(CategorieDemande)
class CategorieDemandeAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    """Catégories GLOBALES de demande (tâche 111) — A, B, C…

    LE TROISIÈME NIVEAU DE « CATÉGORIE » DU RÉFÉRENTIEL, et le seul qui range les
    DEMANDES : les deux autres rangent les types entre eux et les examens sous un
    type. L'écran se ressemble, et c'est voulu — ce sont les mêmes gestes sur des
    sujets différents.

    `actif` est exposé pour la même raison que partout : RETIRER une catégorie de
    la proposition sans la supprimer. Une suppression physique laisserait les
    demandes déjà classées sans catégorie, et l'historique perdrait le classement
    au lieu de le conserver.
    """
    list_display = ['designation', 'famille', 'actif', 'ordre', 'sirccussal']
    list_filter = ['famille', 'actif', 'sirccussal']
    search_fields = ['designation']
    readonly_fields = ['created_at', 'updated_at']


@admin.register(CategorieTypeExamen)
class CategorieTypeExamenAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    """Catégories de TYPE d'examen (tâche 108).

    ELLE CLASSE LES TYPES, là où `CategorieExamen` classe les examens sous un
    type. Les deux écrans se ressemblent, et c'est voulu : ce sont les mêmes
    gestes sur deux niveaux différents.

    `actif` est exposé et filtrable pour la même raison que sur les
    sous-catégories : RETIRER une catégorie de la proposition sans la supprimer.
    Une suppression physique laisserait les types déjà classés sans catégorie, et
    l'historique perdrait le classement au lieu de le conserver.
    """
    list_display = ['designation', 'famille', 'actif', 'ordre', 'sirccussal']
    list_filter = ['famille', 'actif', 'sirccussal']
    search_fields = ['designation']
    readonly_fields = ['created_at', 'updated_at']


@admin.register(CategorieExamen)
class CategorieExamenAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    """Sous-catégories d'examen (tâche 75).

    `actif` est exposé et filtrable : c'est la façon de RETIRER une catégorie de
    la proposition sans la supprimer — une suppression physique laisserait les
    examens déjà classés avec une catégorie vide, et l'historique perdrait la
    classification au lieu de la conserver.
    """
    list_display = ['designation', 'type', 'actif', 'ordre', 'sirccussal']
    list_filter = ['actif', 'type', 'sirccussal']
    search_fields = ['designation']
    readonly_fields = ['created_at', 'updated_at']


@admin.register(Examens)
class ExamensAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    list_display = ['examen', 'type', 'categorie', 'statut', 'prix', 'sirccussal', 'created_at']
    list_filter = ['type', 'categorie', 'statut', 'sirccussal', 'created_at']
    search_fields = ['examen', 'code', 'comment']
    readonly_fields = ['created_at', 'updated_at']

    fieldsets = (
        ('Examen', {
            'fields': ('code', 'examen', 'type', 'categorie', 'statut', 'prix')
        }),
        ('Détails', {
            'fields': ('comment', 'val_normal')
        }),
        ('Système', {
            'fields': ('user', 'sirccussal', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )


@admin.register(ExamEffectuez)
class ExamEffetuezAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    list_display = ['patient', 'examen', 'consultation', 'sirccussal', 'created_at']
    list_filter = ['examen', 'sirccussal', 'created_at']
    search_fields = ['patient__nom', 'examen__examen', 'code']
    readonly_fields = ['created_at', 'updated_at']
    
    fieldsets = (
        ('Examen effectué', {
            'fields': ('code', 'patient', 'examen', 'consultation', 'comment')
        }),
        ('Système', {
            'fields': ('user', 'sirccussal', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )


@admin.register(ResultatPatient)
class ResultatPatientAdmin(SirccussalAdminMixin, admin.ModelAdmin):
    list_display = ['patient', 'examEffect', 'sirccussal', 'created_at']
    list_filter = ['sirccussal', 'created_at']
    search_fields = ['patient__nom', 'resultat', 'interpretation']
    readonly_fields = ['created_at', 'updated_at']
    
    fieldsets = (
        ('Résultat', {
            'fields': ('code', 'patient', 'examEffect', 'resultat', 'interpretation')
        }),
        ('Système', {
            'fields': ('user', 'sirccussal', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )


# Configuration personnalisée pour l'admin
class CentreMedicalAdminConfig:
    """
    Configuration globale pour l'administration du Centre Médical
    """
    
    @staticmethod
    def customize_admin_site():
        """
        Personnaliser le site d'administration
        """
        admin.site.site_header = "Administration Centre Médical"
        admin.site.site_title = "Centre Médical Admin"
        admin.site.index_title = "Gestion du Centre Médical"
    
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
        
        # Ajouter l'action à tous les admins
        for model_admin in [PatientAdmin, MedecinAdmin, ConsultationAdmin]:
            model_admin.actions = [export_to_csv]


@admin.register(ReservationConsultation)
class ReservationConsultationAdmin(admin.ModelAdmin):
    list_display = ['nom', 'telephone', 'specialite', 'date_souhaitee', 'statut', 'created_at', 'sirccussal']
    list_filter = ['statut', 'specialite', 'date_souhaitee', 'created_at', 'sirccussal']
    search_fields = ['nom', 'telephone', 'email', 'motif']
    readonly_fields = ['created_at', 'updated_at', 'confirmed_by', 'confirmed_at']
    
    fieldsets = (
        ('Informations du demandeur', {
            'fields': ('nom', 'telephone', 'email')
        }),
        ('Détails de la réservation', {
            'fields': ('motif', 'specialite', 'medecin', 'date_souhaitee')
        }),
        ('Gestion', {
            'fields': ('statut', 'patient', 'consultation', 'notes', 'sirccussal')
        }),
        ('Métadonnées', {
            'fields': ('created_at', 'updated_at', 'confirmed_by', 'confirmed_at'),
            'classes': ('collapse',)
        }),
    )
    
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.user.is_superuser and request.user.has_perm('CentreMedical.view_all_sirccussal'):
            return qs
        if request.user.surcu:
            return qs.filter(sirccussal=request.user.surcu)
        return qs.none()

# Initialiser la configuration
CentreMedicalAdminConfig.customize_admin_site()
