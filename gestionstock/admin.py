from django.contrib import admin
from django import forms
from django.contrib.auth.models import Group, Permission
from django.contrib.auth.admin import GroupAdmin, UserAdmin
# Register your models here.

from .models import *


# admin.site.register(Monnaie)
# admin.site.register(LocationUser)
# admin.site.register(SommeInventaire)
# admin.site.register(Paramet)




@admin.register(Societe)
class SocieteAdmin(admin.ModelAdmin):
    """Référentiel des SOCIÉTÉS — le niveau qui porte les catalogues métier.

    C'est ici que se crée une société et que se corrige son libellé. Les
    succursales s'y rattachent depuis l'écran « Succursales » de
    `parametrage` (champ `societe`) : une société regroupe donc plusieurs
    sites, qui partagent le même catalogue d'examens, d'étapes et de services
    SANS duplication.

    Les colonnes d'estampille (user, sirccussal, affectation) sont héritées du
    modèle de base et n'ont pas de sens pour un référentiel : elles sont
    exclues du formulaire.
    """
    ordering = ('codesocie', 'libelle')
    # `logo` figure dans la liste pour qu'on VOIE d'un coup d'œil quelles
    # sociétés ont le leur — c'est lui qui s'imprime en tête des documents
    # (tâche 61). Django y affiche le nom du fichier téléversé.
    list_display = ('codesocie', 'libelle', 'ville', 'telephone', 'email',
                    'rccm', 'id_nat', 'nif', 'logo', 'cachet')
    search_fields = ['codesocie', 'libelle']
    exclude = ('user', 'sirccussal', 'affectation')


# TÂCHE 148 — TAUX DE CHANGE PAR SOCIÉTÉ.
#
# Chaque entreprise a le sien : cet écran en montre une ligne par société et
# rend SEUL le taux modifiable (le code et le libellé restent en lecture
# seule). Les sociétés se créent dans l'écran « Société » ci-dessus — pas ici.
@admin.register(TauxChangeSociete)
class TauxChangeSocieteAdmin(admin.ModelAdmin):
    list_display = ('codesocie', 'libelle', 'taux_change', 'indice_vente_produits')
    list_editable = ('taux_change', 'indice_vente_produits')
    fields = ('codesocie', 'libelle', 'taux_change', 'indice_vente_produits')
    readonly_fields = ('codesocie', 'libelle')
    ordering = ('codesocie', 'libelle')

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Femballage)
class EmballageAdmin(admin.ModelAdmin):
    ordering = ('designation',)
    exclude = ("flag", "codesocie")
    list_display = ("emballage","designation")
    search_fields = ['emballage', 'designation']


@admin.register(Ffamilles)
class FamillesAdmin(admin.ModelAdmin):
    ordering = ('designation',)
    exclude = ("flag","codesocie")
    list_display = ("famille","designation")
    search_fields = ['famille', 'designation']


@admin.register(Farticle)
class ArticleAdmin(admin.ModelAdmin):
    """LE CATALOGUE DES PRODUITS — consultation et correction de la famille.

    Cette table n'était pas enregistrée dans l'admin : impossible de vérifier
    pourquoi un médicament créé par la Pharmacie n'apparaissait pas dans la
    prescription, ni de corriger sa famille. Elle est désormais visible ici.

    La CLÉ `article` est en lecture seule : elle est référencée par les lignes
    de prescription, les mouvements et les ordonnances, et la modifier
    casserait ces liens. La FAMILLE reste modifiable : c'est elle qui décide
    qu'un article est prescriptible (« Médicaments ») ou non.

    AJOUT et SUPPRESSION sont désactivés : un produit se crée depuis l'écran
    Pharmacie (qui génère le code et pose l'unité) et ne se supprime pas
    lorsqu'il est déjà référencé par un mouvement de stock.
    """
    ordering = ('designation', 'article')
    list_display = ('article', 'designation', 'famille', 'classe',
                    'LOCATION', 'sirccussal', 'user', 'quantiteu',
                    'prix_vente', 'flag', 'created_at')
    search_fields = ('article', 'designation', 'partnumber')
    list_filter = ('famille', 'classe', 'LOCATION', 'sirccussal', 'flag')
    list_select_related = ('famille', 'classe', 'LOCATION', 'sirccussal',
                           'user')
    readonly_fields = ('article', 'created_at', 'updated_at')
    list_per_page = 50

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
#
# @admin.register(Fclasse)
# class ClassesAdmin(admin.ModelAdmin):
#     ordering = ('designation',)
#     exclude = ("flag", "codesocie")
#     list_display = ("classe","designation")
#     search_fields = ['classe', 'designation']


@admin.register(Flocation)
class LocationAdmin(admin.ModelAdmin):
    """EMPLACEMENTS et POSTES de travail — c'est ici qu'on les renomme.

    `Flocation` porte deux choses que rien ne distingue à l'écran :

      * les POSTES de travail (MEDECIN, INFIRMIER, AFFECTATION, PHARMACIE…) —
        leur `designation` est le nom AFFICHÉ partout : menu, sélecteur de
        session, écrans. Renommer ici renomme l'application entière ;
      * les emplacements de STOCK (magasins, dépôts).

    Le CODE (`location`) ne se change PAS : c'est la clé primaire, et c'est lui
    que comparent les vues et les permissions (`session_module == "AFFECTATION"`).
    Seul le libellé se modifie — encore faut-il savoir lequel est lequel, d'où
    les colonnes ci-dessous, menées par le code et le libellé.

    `location` est en LECTURE SEULE dans le formulaire : la modifier changerait
    la clé d'un poste, ce qui romprait les sessions en cours et les comparaisons
    de code, sans qu'aucun message ne le signale.
    """

    ordering = ('location',)
    # Le couple code + libellé EN PREMIER : c'est ce qu'on vient chercher.
    list_display = ("location", "designation", "categorie", "adresse", "inactivite")
    list_display_links = ("location", "designation")
    list_filter = ('typelocation',)
    search_fields = ['location', 'designation']
    readonly_fields = ('location',)

    @admin.display(description="Catégorie")
    def categorie(self, obj):
        """Libellé lisible du type, au lieu de la lettre brute (M, A, E…)."""
        return obj.get_typelocation_display()
    exclude=('dateinventaire','datejour','majstock','dateinvetactuel','cloture','inactivite','imputation1','imputation2','ctrfac',
    'codesocie','indinventaire','dernierecloturav','ctrach','ctrtransf','ctrajust','ctrrecu','strpapier','cpteclient','estcpte','articauto','ctrart','prixunik','flag')


# @admin.register(Ftiers)
# class TiersAdmin(admin.ModelAdmin):
#     ordering = ('nompostnom',)
#     list_display = ("tiers","nompostnom","nature","adresse","raisonsoc")
#     search_fields = ['nompostnom', 'nature']
    # readonly_fields=['dateinventaire','periode','dernierecloture','datejour','majstock','dateinvetactuel','cloture','inactivite','typelocation',
    # 'codesocie','indinventaire','dernierecloturav','ctrach','ctrtransf','ctrajust','ctrrecu','strpapier','cpteclient','cptetaxe','cptetaxev',
    # 'cptechf','estcpte','articauto','ctrart','prixunik']

#
# @admin.register(Ftaxes)
# class TaxesAdmin(admin.ModelAdmin):
#     ordering = ('designation',)
#     exclude = ("codesocie","application")
#     list_display = ("taxe","designation","taux")
#     search_fields = ['designation']


# @admin.register(Fajustement)
# class AjustementAdmin(admin.ModelAdmin):
#     ordering = ('designation',)
#     list_display = ("ajustement","designation","mvt")
#     search_fields = ['designation']



# @admin.register(Farticle)
# class ArticleAdmin(admin.ModelAdmin):
#     ordering = ('designation',)
#     list_display = ("article","designation","famille","classe","emballagee","emballageu","quantitee")
#     search_fields = ['article', 'designation']
#     # readonly_fields=['dateinventaire','periode','dernierecloture','datejour','majstock','dateinvetactuel','cloture','inactivite','typelocation',
#     # 'codesocie','indinventaire','dernierecloturav','ctrach','ctrtransf','ctrajust','ctrrecu','strpapier','cpteclient','cptetaxe','cptetaxev',
#     # 'cptechf','estcpte','articauto','ctrart','prixunik']


# class MyGroupAdminForm(forms.ModelForm):
#
#     class Meta:
#         model = Group
#         fields = (
#             'name',
#             'permissions',
#         )
#
#     permissions = forms.ModelMultipleChoiceField(
#         # Permission.objects.exclude(content_type__app_label='auth'),
#         Permission.objects.exclude(name__startswith='Can'),
#         # Permission.objects.exclude(content_type__app_label__in=['auth', 'admin', 'sessions', 'users', 'contenttypes']),
#         widget=admin.widgets.FilteredSelectMultiple(('permissions'), False))
#
# class MyGroupAdmin(GroupAdmin):
#     form = MyGroupAdminForm
#     search_fields = ('name',)
#     ordering = ('name',)
#
# class MyUserAdmin(UserAdmin):
#     fieldsets = (
#         (None, {'fields': ('username', 'password')}),
#         (('Personal info'), {'fields': ('first_name', 'last_name', 'email')}),
#         (('Permissions'), {'fields': ('is_active', 'is_staff', 'is_superuser',
#                                       'groups',)}),
#         (('Important dates'), {'fields': ('last_login', 'date_joined')}),
#     )
#
# admin.site.unregister(Group)
# admin.site.register(Group, MyGroupAdmin)
# admin.site.unregister(User)
# admin.site.register(User, MyUserAdmin)
