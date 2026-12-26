from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import *

@admin.register(Sirccussal)
class SirccussalAdmin(admin.ModelAdmin):
    """Succursales (les « sites ») et la SOCIÉTÉ à laquelle chacune appartient.

    C'est ce rattachement qui cloisonne les catalogues métier : deux succursales
    d'une même société partagent les mêmes examens, étapes de consultation,
    services de soins et catégories de malades — sans qu'aucune copie ne soit
    faite par site.

    La colonne « société » est donc affichée et filtrable ici : c'est le geste
    d'administration courant, et il doit se faire sans ouvrir chaque fiche.
    """
    ordering = ('designation',)
    list_display = ('designation', 'lib', 'societe', 'adresse')
    list_filter = ('societe',)
    search_fields = ['designation', 'lib']
    # L'estampille de création n'a pas de sens pour un référentiel de sites.
    exclude = ('user', 'affectation')
# class ProduitAdmin(admin.ModelAdmin):
#     ordering = ('libelle',)
#     list_display = ("id","libelle","prix","categorie")
#     search_fields = ['libelle']
#     def save_model(self, request, obj, form, change):
#         if not obj.created_by:
#             obj.created_by = request.user
#         obj.save()
#
#
#
# @admin.register(Societe)
# class SocieteAdmin(admin.ModelAdmin):
#     ordering = ('-created_at',)
#     list_display = ("id","nom","sigle","created_at")
#     search_fields = ['nom', ]
@admin.register(Paramet)
class ParametAdmin(admin.ModelAdmin):
    ordering = ('libelle',)
    exclude = ("lastperiode","debutperiode","finperiode")
    list_display = ("codesocie","libelle","adresse","fax")
    search_fields = ['codesocie', 'libelle']


# @admin.register(CategorieArticle)
# class CategorieArticleAdmin(admin.ModelAdmin):
#     ordering = ('libelle',)
#     list_display = ("id","libelle")
#     search_fields = ['libelle']

class CustomUserAdmin(UserAdmin):
    list_display = (
        'username','matricule', 'first_name', 'last_name', 'is_staff',
        'is_global','email','surcu','sexe','telephone','adresse','services_affectes'
    )

    # L'affectation est un ManyToMany : sans filtre horizontal, l'administrateur
    # doit Ctrl+clic dans une liste deroulante pour ajouter ou retirer un service
    # (ACCUEIL, AFFECTATION, INFIRMIER...) — source d'erreurs. Les deux volets
    # « disponibles / choisis » rendent l'operation directe et lisible.
    filter_horizontal = ('groups', 'user_permissions', 'affectation')
    list_filter = ('is_staff', 'is_superuser', 'is_global', 'is_active', 'surcu', 'affectation')

    @admin.display(description="Affectations (services)")
    def services_affectes(self, obj):
        """Libelles des services, jamais les codes bruts quand un libelle existe."""
        return ", ".join(
            (a.designation or a.location) for a in obj.affectation.all()
        ) or "—"

    def get_queryset(self, request):
        # La colonne ci-dessus parcourt l'affectation de chaque ligne : une seule
        # requete supplementaire au lieu d'une par utilisateur affiche.
        return super().get_queryset(request).prefetch_related('affectation')

    fieldsets = (
        (None, {
            'fields': ('username', 'password')
        }),
        ('Personal info', {
            'fields': ('matricule','first_name', 'last_name', 'email','surcu','sexe','telephone','adresse')
        }),
        ('Affecations', {
            'fields': (
                'affectation',
            )
        }),
        # BLOC À PART, ET NON DANS « Permissions » : `is_global` n'est PAS une
        # permission Django, c'est une PORTÉE MÉTIER. Le ranger à côté de
        # `is_staff` laisserait croire qu'il ouvre l'administration — le
        # contresens exact que ce champ existe pour éviter.
        ('Portée métier (Laboratoire / Imagerie)', {
            'fields': ('is_global',),
            'description': "Compte central : voit les examens de toutes les "
                           "succursales de sa société. Sans effet en dehors des "
                           "postes Laboratoire et Imagerie.",
        }),
        ('Permissions', {
            'fields': (
                'is_active', 'is_staff', 'is_superuser',
                'groups', 'user_permissions'
            )
        }),
        ('Important dates', {
            'fields': ('last_login', 'date_joined')
        }),
        # ('Additional info', {
        #     'fields': ('add1', 'add1', 'add1')
        # })
    )

    add_fieldsets = (
        (None, {
            'fields': ('username', 'password1', 'password2')
        }),
        ('Personal info', {
            'fields': ('matricule','first_name', 'last_name', 'email','sexe','telephone','adresse')
        }),
        ('Affecations', {
            'fields': (
                'affectation',
            )
        }),
        # BLOC À PART, ET NON DANS « Permissions » : `is_global` n'est PAS une
        # permission Django, c'est une PORTÉE MÉTIER. Le ranger à côté de
        # `is_staff` laisserait croire qu'il ouvre l'administration — le
        # contresens exact que ce champ existe pour éviter.
        ('Portée métier (Laboratoire / Imagerie)', {
            'fields': ('is_global',),
            'description': "Compte central : voit les examens de toutes les "
                           "succursales de sa société. Sans effet en dehors des "
                           "postes Laboratoire et Imagerie.",
        }),
        ('Permissions', {
            'fields': (
                'is_active', 'is_staff', 'is_superuser',
                'groups', 'user_permissions'
            )
        }),
        ('Important dates', {
            'fields': ('last_login', 'date_joined')
        }),
        # ('Additional info', {
        #     'fields': ('add1', 'add1', 'add1')
        # })
    )

admin.site.register(CustomUser, CustomUserAdmin)

#
# @admin.register(CategorieProduit)
# class CategorieProduitAdmin(admin.ModelAdmin):
#     ordering = ('libelle',)
#     list_display = ("id","libelle")
#     search_fields = ['libelle']
#     def save_model(self, request, obj, form, change):
#         if not obj.created_by:
#             obj.created_by = request.user
#         obj.save()
#
#
# @admin.register(Client)
# class ClientAdmin(admin.ModelAdmin):
#     ordering = ('nom',)
#     list_display = ("id","nom","telephone","adresse")
#     search_fields = ['nom']
#     def save_model(self, request, obj, form, change):
#         if not obj.created_by:
#             obj.created_by = request.user
#         obj.save()


