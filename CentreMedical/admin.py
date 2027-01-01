from django.contrib import admin
from .models import *
# Register your models here.

@admin.register(TypeExamen)
class TypeExamenAdmin(admin.ModelAdmin):
    search_fields = ('designation', 'famille', 'categorie_type__designation')

@admin.register(CategorieExamen)
class CategorieExamenAdmin(admin.ModelAdmin):
    search_fields = ('designation', 'type__designation')
    list_display = ('designation', 'type', 'actif', 'inclure_rapports')
    list_filter = ('actif', 'inclure_rapports', 'type__famille')
    list_editable = ('actif', 'inclure_rapports')

@admin.register(CategorieTypeExamen)
class CategorieTypeExamenAdmin(admin.ModelAdmin):
    search_fields = ('designation', 'famille')

@admin.register(CategorieDemande)
class CategorieDemandeAdmin(admin.ModelAdmin):
    search_fields = ('designation', 'famille')

@admin.register(Transfert)
class TransfertAdmin(admin.ModelAdmin):
    search_fields = ('consult__patient__nom', 'consult__numeFiche',
                     'medecin__Nom', 'motif', 'comment')

@admin.register(Examens)
class ExamensAdmin(admin.ModelAdmin):
    search_fields = ('code', 'examen', 'famille', 'type__designation',
                     'categorie__designation')

@admin.register(Patient)
class PatientAdmin(admin.ModelAdmin):
    search_fields = ('nom', 'email', 'telephone', 'profession', 'ville',
                     'commune', 'quartier', 'avenue', 'nationalite')

@admin.register(Contrat)
class ContratAdmin(admin.ModelAdmin):
    search_fields = ('code', 'designation')

@admin.register(Division)
class DivisionAdmin(admin.ModelAdmin):
    search_fields = ('designation',)

@admin.register(CategorieMalade)
class CategorieMaladeAdmin(admin.ModelAdmin):
    search_fields = ('designation', 'statut')


@admin.register(Medecin)
class MedecinAdmin(admin.ModelAdmin):
    """Le référentiel des praticiens — ET des établissements extérieurs.

    Un hôpital EST une ligne `Medecin` de spécialité `HOPITAL` (voir
    `MedecinQuerySet` dans models.py). Le filtre par `Specialite` est donc ce
    qui permet d'ISOLER les hôpitaux pour vérifier ou corriger leurs fiches —
    sans lui, les deux se présentaient dans une liste unique, indiscernables
    autrement qu'en lisant chaque nom.

    `grade` et `fonction` sont affichés et cherchables : c'est là que vit la
    vraie qualification d'un praticien (« Pédiatre »), `Specialite` ne portant
    que le type (MEDICAL / HOPITAL).
    """
    list_display = ('Nom', 'Specialite', 'grade', 'fonction', 'numero_ordre',
                    'signature', 'statue', 'superviseur', 'sirccussal')
    # `superviseur` est dans les FILTRES et MODIFIABLE EN LISTE (tâche 65) :
    # accorder ou retirer la supervision est un geste d'administration
    # courant, et il ne doit pas obliger à ouvrir chaque fiche. Le droit
    # s'accorde fiche par fiche — c'est ce qui le rend auditable.
    list_filter = ('Specialite', 'statue', 'superviseur', 'sirccussal')
    list_editable = ('statue', 'superviseur')
    # `numero_ordre` est CHERCHABLE : c'est par lui qu'on retrouve une fiche
    # quand on n'a que l'immatriculation sous les yeux (tâche 61).
    search_fields = ('Nom', 'Specialite', 'grade', 'fonction', 'numero_ordre')
    ordering = ('Nom',)


@admin.register(Emplacement)
class EmplacementAdmin(admin.ModelAdmin):
    list_display = ('reference', 'chambre', 'lit', 'designation', 'statut')
    list_editable = ('statut',)
    list_filter = ('statut',)
    search_fields = ('reference', 'chambre', 'lit')


@admin.register(PrescriptionMedicale)
class PrescriptionMedicaleAdmin(admin.ModelAdmin):
    list_display = ('consultation', 'date_prescription', 'medecin', 'infirmiere', 'emplacement')
    list_filter = ('date_prescription',)
    search_fields = ('consultation__numeFiche', 'medecin__Nom')


@admin.register(RapportSurveillanceInfirmiere)
class RapportSurveillanceInfirmiereAdmin(admin.ModelAdmin):
    list_display = ('id', 'date', 'patient', 'infirmiere', 'prescription')
    list_filter = ('date',)
    search_fields = ('patient__nom', 'infirmiere__username')


@admin.register(DecisionConsultation)
class DecisionConsultationAdmin(admin.ModelAdmin):
    list_display = ('designation', 'code', 'ordre', 'actif')
    list_editable = ('ordre', 'actif')
    list_filter = ('actif',)
    ordering = ('ordre', 'id')
    search_fields = ('designation', 'code')


@admin.register(TypeTraitement)
class TypeTraitementAdmin(admin.ModelAdmin):
    # Référentiel des types de traitement : il remplace les choix figés dans le
    # code. `exige_emplacement` est LA règle métier qui était écrite en dur
    # (« SEJOUR »), elle doit donc être réglable d'ici — c'est ce qui permet
    # d'ajouter un type sans toucher au code.
    list_display = ('designation', 'code', 'ordre', 'actif', 'exige_emplacement', 'facturable')
    list_editable = ('ordre', 'actif', 'exige_emplacement', 'facturable')
    list_filter = ('actif', 'exige_emplacement')
    ordering = ('ordre', 'id')
    search_fields = ('designation', 'code')


@admin.register(EtapeConsultation)
class EtapeConsultationAdmin(admin.ModelAdmin):
    # `paraclinique` est le pendant de `diagnostique` : c'est lui qui decide de
    # l'affichage du bloc de prescription d'examens sur l'ecran de consultation.
    # Il doit donc etre modifiable d'ici : la migration ne marque « Examen
    # clinique » que si cette etape porte exactement ce nom. Sur une base ou le
    # referentiel differe, sans ce champ l'ecran resterait bloque sans recours.
    # `alimente_diagnostic` est INDÉPENDANT de `diagnostique` : il dit qu'une
    # étape (souvent intermédiaire) reporte son observation et sa décision vers
    # le Diagnostic, sans terminer la consultation. Les deux colonnes sont
    # éditables ici pour que les quatre combinaisons soient réglables sans code.
    # `recurrente` est le cinquieme declencheur, independant des quatre autres :
    # il dit qu'une etape peut etre enregistree PLUSIEURS FOIS dans la meme
    # consultation, une fois par venue (suivi et controle). Sans lui, le
    # referentiel « Suivi et controle » ne pouvait produire qu'un enregistrement,
    # corrige en place a chaque retour du patient.
    # `soapt` est le sixieme declencheur, independant des cinq autres : il donne
    # a l'etape les cinq champs Subjectif / Objectif / Analyse / Plan /
    # Traitement. Il est SEPARE de `recurrente` parce qu'une etape qui se repete
    # n'est pas forcement un suivi clinique (« Antecedents » se repete sans se
    # lire en S/O/A/P/T) : les deux proprietes se combinent librement, et c'est
    # ici qu'on les regle sans toucher au code.
    # `resultats_paracliniques` est le septieme, independant des six autres, et
    # il forme une PAIRE avec `paraclinique` : l'un dit ou l'on DEMANDE les
    # examens, l'autre ou l'on en LIT les resultats. La migration n'en marque
    # aucune : c'est ici qu'on designe l'etape « Resultats examens
    # paracliniques », puisque son nom n'est pas garanti d'une base a l'autre.
    list_display = ('designation', 'ordre', 'obligatoire', 'actif', 'auto_terminee',
                    'diagnostique', 'alimente_diagnostic', 'exige_prescription', 'paraclinique',
                    'resultats_paracliniques', 'recurrente', 'soapt', 'regroupee',
                    'sirccussal')
    list_editable = ('ordre', 'obligatoire', 'actif', 'auto_terminee', 'diagnostique',
                     'alimente_diagnostic', 'exige_prescription', 'paraclinique',
                     'resultats_paracliniques', 'recurrente', 'soapt', 'regroupee')
    list_filter = ('sirccussal__societe', 'sirccussal', 'regroupee', 'actif',
                   'obligatoire', 'diagnostique', 'alimente_diagnostic',
                   'exige_prescription', 'paraclinique', 'resultats_paracliniques',
                   'recurrente', 'soapt')
    ordering = ('ordre', 'id')
    search_fields = ('designation',)


class EtapeChampOptionInline(admin.TabularInline):
    """Options d'un champ, éditées SUR la fiche du champ.

    Une case à cocher n'a de sens qu'avec ses options sous les yeux : on les
    ajoute ici, dans l'ordre d'affichage, sans quitter l'écran. Créer une option
    ne demande donc aucune modification du code — c'est un référentiel.
    """
    model = EtapeChampOption
    extra = 1
    fields = ('ordre', 'libelle', 'actif')
    ordering = ('ordre', 'id')


@admin.register(EtapeChamp)
class EtapeChampAdmin(admin.ModelAdmin):
    """Champs saisissables d'une étape (dont MULTI_CHECKBOX).

    C'est ici que se configure une étape « Antécédents » : on choisit son type
    (`Choix multiples`), puis on liste ses options — Diabète, Hypertension,
    Asthme… Ajouter une option ne touche ni au code ni aux enregistrements déjà
    faits.

    `code` est l'identifiant STABLE du champ : c'est lui qui relie une valeur
    enregistrée à sa définition. Le libellé, lui, peut être renommé librement.
    """
    list_display = ('libelle', 'code', 'etape', 'type', 'ordre', 'obligatoire', 'actif')
    list_editable = ('ordre', 'obligatoire', 'actif')
    list_filter = ('type', 'actif', 'obligatoire', 'etape')
    search_fields = ('libelle', 'code')
    ordering = ('etape__ordre', 'ordre', 'id')
    inlines = [EtapeChampOptionInline]
    # Le périmètre suit déjà celui de l'étape : inutile de le ressaisir ici.
    exclude = ('user',)


@admin.register(ConsultationEtapeValeur)
class ConsultationEtapeValeurAdmin(admin.ModelAdmin):
    """Valeurs saisies — en LECTURE SEULE.

    Elles s'enregistrent depuis l'écran de consultation, jamais à la main : une
    valeur corrigée ici ne serait reliée à aucun acte médical, et fausserait les
    comptages (« combien de patients diabétiques ? »). Cet écran sert à
    CONSULTER et à exporter, pas à saisir.
    """
    list_display = ('consultation_etape', 'champ', 'option', 'valeur')
    list_filter = ('champ',)
    search_fields = ('valeur', 'option__libelle', 'champ__libelle')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(AntecedentPatient)
class AntecedentPatientAdmin(admin.ModelAdmin):
    """Le dossier d'antécédents du patient — CONSULTATION seule.

    Les lignes s'ajoutent, se corrigent et se retirent depuis l'écran de
    consultation : une écriture faite ici ne serait reliée à aucun acte médical
    et contournerait les contrôles de poste et de périmètre. Cet écran sert à
    relire l'historique, y compris les entrées en suppression logique.
    """
    list_display = ('patient', 'libelle', 'categorie', 'date_antecedent',
                    'supprime', 'consultation', 'created_at')
    list_filter = ('supprime', 'categorie')
    search_fields = ('patient__nom', 'libelle', 'description')
    ordering = ('-created_at', '-id')
    list_select_related = ('patient', 'consultation')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ModificationPassage)
class ModificationPassageAdmin(admin.ModelAdmin):
    """Journal des corrections d'affectation — LECTURE SEULE.

    Il est écrit par l'endpoint du Triage, jamais à la main : une trace ajoutée
    ici ne correspondrait à aucune action réelle.
    """
    list_display = ('passage', 'ancien_service', 'nouveau_service',
                    'ancien_motif', 'nouveau_motif', 'ancien_medecin',
                    'nouveau_medecin', 'user', 'created_at')
    list_filter = ('ancien_service', 'nouveau_service')
    search_fields = ('passage__patient__nom', 'passage__consultation__numeFiche')
    ordering = ('-created_at', '-id')
    list_select_related = ('passage', 'ancien_service', 'nouveau_service',
                           'ancien_motif', 'nouveau_motif', 'ancien_medecin',
                           'nouveau_medecin', 'user')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ConsultationEtape)
class ConsultationEtapeAdmin(admin.ModelAdmin):
    # `resultat` etait absent de cette liste : le contenu saisi par le medecin
    # n'etait consultable nulle part ailleurs (l'ecran de consultation ne
    # l'affichait que pour l'etape en cours). Il est desormais visible ici.
    # `passage` permet de voir de quelle VENUE vient un suivi : une etape
    # recurrente a plusieurs enregistrements dans la meme consultation.
    list_display = ('consultation', 'etape', 'passage', 'ordre', 'statut',
                    'date_debut', 'date_fin', 'resultat')
    list_filter = ('statut',)
    ordering = ('-id',)
    search_fields = ('consultation__numeFiche', 'etape__designation', 'resultat')


@admin.register(ExamEffectuez)
class ExamEffectuezAdmin(admin.ModelAdmin):
    # Les demandes d'examen n'etaient consultables nulle part dans l'admin, alors
    # que c'est la table que partagent le medecin, le laboratoire et l'imagerie.
    # `statut` est en tete de filtre : c'est par lui qu'on verifie, apres
    # deploiement, que le rattrapage de la migration a bien classe l'existant
    # (DEMANDE pour les demandes en attente, REALISE pour celles deja pourvues
    # d'un resultat) et qu'on suit la file de travail du laboratoire.
    list_display = ('statut', 'code', 'patient', 'examen', 'consultation', 'user',
                    'valide_par', 'date_validation', 'mode_prise_en_charge', 'created_at')
    list_filter = ('statut', 'mode_prise_en_charge', 'examen__type__famille')
    list_editable = ('mode_prise_en_charge',)
    ordering = ('-id',)
    search_fields = ('code', 'patient__nom', 'examen__examen',
                     'consultation__numeFiche', 'comment')
    list_select_related = ('patient', 'examen', 'consultation', 'user', 'valide_par')


@admin.register(Passage)
class PassageAdmin(admin.ModelAdmin):
    # Une venue pendant un épisode de soin. C'est la table que la réception
    # interroge pour construire les listes du jour, et celle qui porte les
    # constantes d'une venue de retour : le médecin y lit le motif de chaque
    # passage pour comprendre pourquoi le patient est revenu.
    list_display = ('patient', 'consultation', 'motif', 'date_arrivee', 'heure_arrivee',
                    'medecin', 'infirmiere')
    list_filter = ('motif', 'date_arrivee')
    ordering = ('-date_arrivee', '-id')
    search_fields = ('patient__nom', 'consultation__numeFiche', 'motif__designation')
    list_select_related = ('patient', 'consultation', 'motif', 'medecin', 'infirmiere')
    date_hierarchy = 'date_arrivee'


@admin.register(MotifPassage)
class MotifPassageAdmin(admin.ModelAdmin):
    list_display = ('designation', 'code', 'ordre', 'actif', 'services_libelles')
    list_editable = ('ordre', 'actif')
    list_filter = ('actif', 'services')
    ordering = ('ordre', 'id')
    search_fields = ('designation', 'code')
    # Tâche 117, phase 3 : les motifs applicables à certains services
    # seulement. Laisser vide = proposé partout (comportement historique).
    filter_horizontal = ('services',)

    def services_libelles(self, obj):
        return ', '.join(s.designation or s.code or '—'
                         for s in obj.services.all()) or 'Tous'
    services_libelles.short_description = 'Services'


# ===========================================================================
# MÉDECINE DU TRAVAIL (tâche 117)
# ===========================================================================
# Les deux catalogues sont administrables, comme ceux des motifs et des
# services : ajouter un risque ou un EPI ne demande aucune modification du code.
@admin.register(RisqueProfessionnel)
class RisqueProfessionnelAdmin(admin.ModelAdmin):
    search_fields = ('code', 'designation')

@admin.register(EPI)
class EPIAdmin(admin.ModelAdmin):
    search_fields = ('code', 'designation')


@admin.register(FicheAptitudePhysique)
class FicheAptitudePhysiqueAdmin(admin.ModelAdmin):
    list_display = ('consultation', 'employeur', 'poste', 'aptitude',
                    'date_reevaluation', 'sirccussal')
    list_filter = ('aptitude', 'sirccussal')
    ordering = ('-id',)
    search_fields = ('consultation__numeFiche', 'consultation__patient__nom',
                     'employeur', 'poste', 'conclusion_medicale')
    list_select_related = ('consultation', 'consultation__patient', 'sirccussal')
    filter_horizontal = ('risques', 'epi', 'antecedents')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(ResultatPatient)
class ResultatPatientAdmin(admin.ModelAdmin):
    # Les resultats du laboratoire n'etaient consultables nulle part dans
    # l'administration, alors que c'est la donnee medicale produite par le
    # circuit des examens. `interpretation` etait de surcroit impossible a
    # saisir depuis l'ecran du laboratoire avant le lot 3.
    list_display = ('examEffect', 'patient', 'resultat_court', 'sirccussal', 'user', 'created_at')
    list_filter = ('sirccussal',)
    ordering = ('-id',)
    search_fields = ('code', 'patient__nom', 'resultat', 'interpretation',
                     'examEffect__examen__examen')
    list_select_related = ('examEffect', 'patient', 'sirccussal', 'user')

    @admin.display(description="Résultat")
    def resultat_court(self, obj):
        txt = (obj.resultat or '').strip()
        return (txt[:60] + '…') if len(txt) > 60 else (txt or '—')


@admin.register(ServiceSoin)
class ServiceSoinAdmin(admin.ModelAdmin):
    list_display = ('designation', 'code', 'ordre', 'actif', 'facturable', 'orientations_libelles')
    list_editable = ('ordre', 'actif', 'facturable')
    list_filter = ('actif',)
    ordering = ('ordre', 'designation')
    search_fields = ('designation', 'code')
    filter_horizontal = ('orientations',)

    def orientations_libelles(self, obj):
        return ', '.join(o.location for o in obj.orientations.all()) or '—'
    orientations_libelles.short_description = 'Orientations'

@admin.register(MesureSignesVitaux)
class MesureSignesVitauxAdmin(admin.ModelAdmin):
    """La feuille de surveillance des signes vitaux (tâche 66).

    Consultable et corrigeable depuis l'administration : c'est le recours quand
    une mesure a été saisie sur le mauvais patient. Les lignes créées
    automatiquement depuis un passage portent `origine='PASSAGE'` — les modifier
    ici ne change PAS le passage d'origine, qui garde ses propres constantes.
    """
    list_display = ('id', 'date', 'heure', 'patient', 'origine', 'infirmiere',
                    'temperature', 'tention', 'pouls', 'frequence_respiratoire',
                    'saturation')
    list_filter = ('origine',)
    ordering = ('-date', '-heure', '-id')
    search_fields = ('patient__nom', 'infirmiere__username', 'obs')
    readonly_fields = ('created_at', 'updated_at')
    date_hierarchy = 'date'


@admin.register(TraitementInfirmier)
class TraitementInfirmierAdmin(admin.ModelAdmin):
    list_display = ('id', 'consultation', 'infirmiere', 'statut', 'created_at')
    list_filter = ('statut',)
    ordering = ('-id',)
    search_fields = ('consultation__numeFiche', 'consultation__patient__nom', 'infirmiere__username')


@admin.register(ObservationInfirmiere)
class ObservationInfirmiereAdmin(admin.ModelAdmin):
    list_display = ('id', 'traitement', 'infirmiere', 'soin_effectue', 'dose', 'date_soin', 'resultat')
    list_filter = ('resultat',)
    ordering = ('-id',)
    search_fields = ('traitement__consultation__patient__nom', 'soin_effectue')

@admin.register(PrescriptionLigne)
class PrescriptionLigneAdmin(admin.ModelAdmin):
    # `injectable` est en liste et en filtre : c'est par ICI qu'un
    # administrateur marque les lignes déjà enregistrées. Le médecin, lui, le
    # fait sur la ligne de prescription qu'il compose (tâche 52).
    list_display = ('id', 'prescription', 'medicament', 'quantite', 'posologie',
                    'frequence', 'duree_jours', 'injectable')
    list_filter = ('injectable',)
    ordering = ('-id',)
    search_fields = ('medicament', 'prescription__consultation__patient__nom')

@admin.register(AdministrationMedicament)
class AdministrationMedicamentAdmin(admin.ModelAdmin):
    list_display = ('id', 'date', 'ligne', 'moment', 'ordre')
    list_filter = ('date', 'moment')
    ordering = ('-id',)
    search_fields = ('ligne__medicament', 'ligne__prescription__consultation__patient__nom',
                     'moment', 'user__username')

@admin.register(SuiviAdministration)
class SuiviAdministrationAdmin(admin.ModelAdmin):
    list_display = ('id', 'administration', 'infirmiere', 'statut', 'date_heure', 'motif')
    list_filter = ('statut',)
    ordering = ('-id',)
    search_fields = ('administration__ligne__medicament', 'infirmiere__username',
                     'statut', 'motif', 'observation')


@admin.register(Consultation)
class ConsultationAdmin(admin.ModelAdmin):
    """Consultation = signes vitaux + affectation du patient.

    Deux affectations differentes coexistent sur cet enregistrement, et les
    confondre est l'erreur facile :

    - `medecin` / `infirmiere` : a QUI le patient est confie (l'affectation
      metier, celle que l'ecran Affectation renseigne ; un seul des deux) ;
    - `affectation` : le POSTE (session active) depuis lequel la ligne a ete
      creee, herite de TimespantedModel. C'est une trace, pas un reglage :
      elle est donc en lecture seule.

    Un patient peut avoir PLUSIEURS consultations dans la meme journee : la
    regle « une seule par jour » a ete supprimee. `raw_id_fields` evite de
    charger la liste complete des patients (plusieurs
    milliers de lignes) a chaque affichage du formulaire.
    """

    list_display = ('id', 'numeFiche', 'patient', 'medecin', 'infirmiere',
                    'statut', 'niveau_urgence', 'affectation', 'created_at',
                    'cloture_par', 'date_cloture')
    list_filter = ('statut', 'niveau_urgence', 'affectation')
    search_fields = ('numeFiche', 'patient__nom', 'medecin__Nom',
                     'infirmiere__username', 'infirmiere__first_name', 'infirmiere__last_name')
    date_hierarchy = 'created_at'
    ordering = ('-created_at',)
    list_per_page = 25
    raw_id_fields = ('patient', 'medecin', 'infirmiere')
    readonly_fields = ('affectation', 'user', 'sirccussal', 'created_at', 'updated_at')

    fieldsets = (
        ("Patient", {
            'fields': ('patient', 'numeFiche')
        }),
        ("Affectation du patient (un seul des deux)", {
            'fields': ('medecin', 'infirmiere')
        }),
        ("Signes vitaux", {
            'fields': ('temperature', 'tention', 'poids', 'taille', 'pouls',
                       'saturation', 'frequence_respiratoire', 'etat_general')
        }),
        ("Urgence et douleur", {
            'fields': ('niveau_urgence', 'niveau_douleur')
        }),
        ("Suivi", {
            # La cloture explicite : le medecin cloture sans motif, le poste
            # affectation avec un motif obligatoire (voir `cloturer_consultation`).
            'fields': ('statut', 'cloture_par', 'date_cloture', 'motif_cloture')
        }),
        ("Tracabilite (lecture seule)", {
            'fields': ('affectation', 'user', 'sirccussal', 'created_at', 'updated_at')
        }),
    )


# ===========================================================================
# CERTIFICATS D'APTITUDE (tâche 121)
# ===========================================================================
# L'admin est en LECTURE SEULE : un certificat délivré ne se corrige pas, il se
# remplace par une NOUVELLE délivrance (nouvelle référence). Le compteur reste
# visible pour comprendre la séquence attribuée.
@admin.register(CompteurCertificat)
class CompteurCertificatAdmin(admin.ModelAdmin):
    list_display = ('annee', 'categorie', 'dernier')
    list_filter = ('annee', 'categorie')
    ordering = ('-annee', 'categorie')
    readonly_fields = ('annee', 'categorie', 'dernier')
    search_fields = ('annee', 'categorie')


@admin.register(CertificatAptitude)
class CertificatAptitudeAdmin(admin.ModelAdmin):
    list_display = ('reference', 'patient', 'consultation', 'date_delivrance',
                    'medecin_signataire', 'categorie', 'sequence')
    list_filter = ('annee', 'categorie', 'sirccussal')
    search_fields = ('reference', 'patient__nom')
    ordering = ('-date_delivrance', '-id')
    readonly_fields = ('reference', 'annee', 'categorie', 'sequence', 'patient',
                       'consultation', 'fiche', 'date_delivrance',
                       'medecin_signataire', 'contenu', 'user', 'sirccussal',
                       'created_at', 'updated_at')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

@admin.register(RegleTarifaire)
class RegleTarifaireAdmin(admin.ModelAdmin):
    list_display = ('id', 'service', 'motif', 'type_traitement', 'type_regle', 'montant_usd',
                    'montant_cdf', 'devise', 'actif')
    list_filter = ('type_regle', 'devise', 'actif', 'service')
    search_fields = ('libelle', 'service__designation', 'motif__designation')

@admin.register(Facture)
class FactureAdmin(admin.ModelAdmin):
    list_display = ('reference', 'patient', 'passage', 'statut', 'total_usd',
                    'total_cdf', 'reste_usd', 'reste_cdf', 'created_at')
    list_filter = ('statut', 'devise')
    search_fields = ('reference', 'patient__nom', 'passage__patient__nom')

@admin.register(LigneFacture)
class LigneFactureAdmin(admin.ModelAdmin):
    list_display = ('facture', 'designation', 'quantite', 'montant_usd',
                    'montant_cdf', 'type_regle')
    search_fields = ('designation', 'facture__reference', 'facture__patient__nom')

@admin.register(Paiement)
class PaiementAdmin(admin.ModelAdmin):
    list_display = ('facture', 'montant_usd', 'montant_cdf', 'mode', 'date_paiement')
    list_filter = ('mode',)
    search_fields = ('facture__reference', 'facture__patient__nom', 'observation')

@admin.register(PriseEnCharge)
class PriseEnChargeAdmin(admin.ModelAdmin):
    list_display = ('tiers', 'facture', 'patient', 'montant_couvert_usd',
                    'montant_couvert_cdf', 'actif')
    list_filter = ('actif',)
    search_fields = ('tiers', 'facture__reference', 'patient__nom')

@admin.register(ParametreFacturationSociete)
class ParametreFacturationSocieteAdmin(admin.ModelAdmin):
    list_display = ('societe', 'etablissement', 'facturation_active',
                    'facturation_avant_triage', 'facturation_avant_consultation',
                    'paiement_partiel_autorise', 'exoneration_autorisee')
    list_filter = ('facturation_active', 'paiement_partiel_autorise')
    filter_horizontal = ('services_factures', 'services_exoneres',
                         'postes_validation', 'postes_annulation')

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.user.is_superuser or not getattr(request.user, 'surcu_id', None):
            return qs
        societe_id = getattr(getattr(request.user, 'surcu', None), 'societe_id', None)
        if societe_id:
            return qs.filter(societe_id=societe_id)
        return qs.none()

    def save_model(self, request, obj, form, change):
        if (not obj.societe_id and getattr(request.user, 'surcu', None)
                and request.user.surcu.societe_id):
            obj.societe_id = request.user.surcu.societe_id
        super().save_model(request, obj, form, change)


@admin.register(PrestationFacturable)
class PrestationFacturableAdmin(admin.ModelAdmin):
    list_display = ('id', 'source_type', 'designation', 'patient', 'passage',
                    'service_destination', 'montant_usd', 'montant_cdf', 'statut')
    list_filter = ('source_type', 'statut')
    search_fields = ('designation', 'patient__nom', 'passage__patient__nom')


@admin.register(ActeMedical)
class ActeMedicalAdmin(admin.ModelAdmin):
    list_display = ('code', 'libelle', 'categorie', 'actif', 'montant_usd', 'montant_cdf', 'mode_facturation')
    list_filter = ('actif', 'mode_facturation', 'categorie')
    list_editable = ('actif',)
    search_fields = ('code', 'libelle', 'description')


@admin.register(ObservationActe)
class ObservationActeAdmin(admin.ModelAdmin):
    list_display = ('observation', 'acte', 'patient', 'professionnel', 'date_heure', 'statut')
    list_filter = ('statut', 'acte')
    search_fields = ('acte__libelle', 'patient__nom')


class OrdonnanceSoinLigneInline(admin.TabularInline):
    model = OrdonnanceSoinLigne
    extra = 0


@admin.register(OrdonnanceSoins)
class OrdonnanceSoinsAdmin(admin.ModelAdmin):
    list_display = ('id', 'patient', 'infirmiere', 'traitement_infirmier', 'date_prescription', 'statut')
    list_filter = ('statut',)
    search_fields = ('patient__nom', 'infirmiere__username')
    inlines = [OrdonnanceSoinLigneInline]
