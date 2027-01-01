from django.db import models
import uuid
from django.db.models import F, Subquery, OuterRef
from django.db.models.functions import Coalesce, Lower
from datetime import date as _date, datetime as _datetime, time as _time, timedelta
from gestionstock.models import Farticle, Femballage, Ffamilles, Fmvts
# Create your models here.
from parametrage.models import CustomUser,Flocation,CategorieArticle,TimespantedModel,Sirccussal
from stock.contexts import affectation_courante, utilisateur_courant
from django.utils import timezone
from django.contrib.auth import get_user_model
from gestionstock.models import etatbesoin

cat_medical=(
    ('L', 'Local'),
    ('E', 'Externe'),
)

devise = (
     ('USD', 'USD'),
    ('FC', 'FC'),
)

sexe = (
     ('M', 'MASCULIN'),
    ('F', 'FEMININ'),
)
etat = (
     ('C', 'CELIBATAIRE'),
    ('M', 'MARIEE'),
)

specialite = (
    ('HOPITAL', 'HOPITAL'),
    ('MEDICAL', 'MEDICAL'),
)

niveau_urgence = (
    ('FAIBLE', 'Faible'),
    ('MOYEN', 'Moyen'),
    ('ELEVE', 'Élevé'),
)

statut_categorie = (
    ('EXTERNE', 'Personne externe'),
    ('ENTREPRISE', 'Entreprise'),
    ('AGENT', 'Agent'),
)

statut_consultation = (
    ('EN_COURS', 'En cours'),
    ('TERMINEE', 'Terminée'),
)

# Groupes sanguins du système ABO / Rhésus. Les HUIT valeurs, et rien d'autre :
# un groupe sanguin n'est pas une donnée qu'un établissement étend, contrairement
# à un motif de passage ou à un type de traitement. Une liste figée évite donc
# une table de référentiel, un écran d'administration et un filtrage par société
# pour huit valeurs qui ne changeront jamais.
#
# Le libellé porte le signe (« O+ »), le code le porte aussi : les deux sont
# lisibles tels quels sur une fiche, un rapport ou une impression.
GROUPES_SANGUINS = (
    ('A+', 'A+'), ('A-', 'A-'),
    ('B+', 'B+'), ('B-', 'B-'),
    ('AB+', 'AB+'), ('AB-', 'AB-'),
    ('O+', 'O+'), ('O-', 'O-'),
)

# Comment un patient a changé de médecin. Les trois cas passent désormais par la
# même fonction (`_deplacer_patient`), mais restent distinguables dans
# l'historique : une réorientation décidée à l'accueil n'est pas un transfert
# décidé par un médecin, ni un envoi vers un hôpital extérieur.
TYPES_MOUVEMENT = (
    ('REORIENTATION', 'Réorientation'),
    ('INTERNE', 'Transfert interne'),
    ('EXTERNE', 'Transfert externe'),
    ('INTER_SUCCURSALE', 'Transfert inter-succursale'),
)

# Décisions qui MAINTIENNENT le patient dans le circuit de soins : elles seules
# exigent l'observation infirmière avant toute administration de traitement.
#
# « Libérer » et « Transférer » font au contraire SORTIR le patient : réclamer
# une fiche d'observation pour un patient qui quitte l'établissement n'a pas de
# sens, et bloquait une administration légitime. Pour ces deux décisions, le
# suivi des traitements reste donc libre.
#
# Les codes sont ceux du RÉFÉRENTIEL ACTIF. `accueil_stats` tolère en plus
# « Ambulant » et « Hospitalisé » : ce sont d'anciens libellés conservés pour
# d'anciens diagnostics, ils n'existent plus dans le référentiel des décisions.
CODES_CIRCUIT_INFIRMIER = ('EN_OBSERVATION', 'NON_INTERNER', 'INTERNER')

# Type de traitement : il vivait ici en CHOIX FIGÉS dans le code, si bien
# qu'ajouter « Consultation externe » demandait une modification du code ET une
# migration. Il est devenu une TABLE (`TypeTraitement`, plus bas) : le
# référentiel se gère comme celui des décisions ou des motifs de passage, sans
# toucher au code.

statut_etape = (
    ('EN_ATTENTE', 'En attente'),
    ('EN_COURS', 'En cours'),
    ('TERMINEE', 'Terminée'),
)

# Décisions thérapeutiques (référence backend, exposée via l'API)
DECISIONS_THERAPEUTIQUES = [
    {'code': 'INTERNER', 'libelle': 'INTERNER'},
    {'code': 'NON_INTERNER', 'libelle': 'NON INTERNER'},
    {'code': 'LIBERER', 'libelle': 'LIBERER'},
    {'code': 'TRANSFERER', 'libelle': 'TRANSFERER'},
]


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

class TimespantedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    user = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True)
    sirccussal = models.ForeignKey(Sirccussal, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Succursale")
    # Contexte de travail au moment de l'action : le poste (session active) dans
    # lequel l'utilisateur se trouvait. Renseigné automatiquement par save() ;
    # reste NULL pour l'historique antérieur à sa mise en place.
    affectation = models.ForeignKey(
        Flocation, on_delete=models.SET_NULL, null=True, blank=True, editable=False,
        related_name='+', verbose_name="Affectation (session active)")

    # Manager par défaut
    objects = SirccussalManager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        # Assigner automatiquement un utilisateur par défaut si aucun n'est défini
        # if not self.user_id:
        #     try:
        #         # Essayer de récupérer le premier superutilisateur
        #         User = get_user_model()
        #         super_user = User.objects.filter(is_superuser=True).first()
        #         if super_user:
        #             self.user = super_user
        #     except:
        #         pass

        # Identité : l'utilisateur de la requête en cours, si la vue ne l'a pas
        # posé — une action ne doit jamais être attribuée au mauvais compte.
        if not self.user_id:
            self.user = utilisateur_courant()

        # Figer l'affectation/session active du moment (traçabilité). On ne
        # réécrit jamais une valeur déjà présente : une action passée ne change
        # pas quand l'utilisateur change de session.
        if not self.affectation_id:
            self.affectation_id = affectation_courante()

        # Assigner automatiquement le sirccussal de l'utilisateur si aucun n'est défini
        if not self.sirccussal_id and self.user and self.user.surcu:
            self.sirccussal = self.user.surcu

        super().save(*args, **kwargs)

class Patient(TimespantedModel):
    date = models.DateField(blank=True, null=True, default=timezone.now)
    # Heure d'arrivée (heure murale saisie à la réception, pas un instant UTC) :
    # complète `date`, qui porte déjà la date d'arrivée.
    heure_arrivee = models.TimeField(blank=True, null=True, verbose_name="Heure d'arrivée")
    nom = models.CharField(db_column='NOM', max_length=50, blank=True, null=True)
    sexe = models.CharField(db_column='SEXE', max_length=50, blank=True, null=True, choices=sexe)
    statut = models.CharField(db_column='STATUT', max_length=50, blank=True, null=True)
    date_nais = models.CharField(max_length=50, blank=True, null=True)
    etat_civil = models.CharField(db_column='ETATCIVIL', max_length=50, blank=True, null=True, choices=etat)
    nationalite = models.CharField(max_length=100, blank=True, null=True, verbose_name="Nationalité")
    avenue = models.CharField(max_length=100, blank=True, null=True, verbose_name="Avenue")
    quartier = models.CharField(max_length=100, blank=True, null=True, verbose_name="Quartier")
    commune = models.CharField(max_length=100, blank=True, null=True, verbose_name="Commune")
    district = models.CharField(max_length=100, blank=True, null=True, verbose_name="District")
    ville = models.CharField(max_length=100, blank=True, null=True, verbose_name="Ville")
    categorie_malade = models.ForeignKey('CategorieMalade', on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Catégorie malade")
    service_soin = models.ForeignKey('ServiceSoin', on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Service de soins")
    plainte = models.TextField(blank=True, null=True, verbose_name="Plainte malade")
    # PROFESSION : texte LIBRE, et non référentiel. Les métiers sont trop variés
    # et trop mouvants pour une liste figée, et cette information sert à situer
    # le patient, pas à le classer pour un traitement statistique.
    profession = models.CharField(max_length=100, blank=True, null=True,
                                  verbose_name="Profession")
    # GROUPE SANGUIN : liste figée (voir `GROUPES_SANGUINS`). Nullable, comme
    # tous les champs ajoutés après coup — les patients déjà enregistrés restent
    # avec une valeur vide, sans qu'aucune donnée ne soit perdue ni devinée.
    groupe_sanguin = models.CharField(max_length=3, choices=GROUPES_SANGUINS,
                                      blank=True, null=True,
                                      verbose_name="Groupe sanguin")
    telephone = models.CharField(db_column='TELEPHONE', max_length=50, blank=True, null=True)
    etat = models.CharField(max_length=50, blank=True, null=True)
    email = models.CharField(max_length=50, blank=True, null=True)

    class Meta:
        verbose_name = "Patient"
        verbose_name_plural = "Patients"
        indexes = [
            models.Index(fields=['sirccussal', 'nom']),
            models.Index(fields=['sirccussal', 'created_at']),
        ]

    def __str__(self):
        return f"{self.nom} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"

    @property
    def adresse_complete(self):
        """Adresse structurée (Avenue, Quartier, Commune, District, Ville)."""
        return ", ".join(p for p in (
            self.avenue, self.quartier, self.commune, self.district, self.ville
        ) if p)

    # ------------------------------------------------------------------
    # IDENTITÉ DU PATIENT — SOURCE UNIQUE D'AFFICHAGE (demande utilisateur).
    #
    # La base porte des CODES (`M` / `F`), et plusieurs écrans les
    # interprétaient chacun à leur façon — dont un test `== "1"` qui affichait
    # « Féminin » à tous les hommes. Les libellés sont désormais calculés ICI,
    # une seule fois, et les écrans les lisent au lieu de réécrire la règle.
    # ------------------------------------------------------------------
    @property
    def sexe_libelle(self):
        """« Masculin », « Féminin », ou la valeur brute si elle est inconnue.

        L'absence n'est jamais traduite par un sexe supposé : elle rend une
        chaîne vide, que l'écran affiche comme « — ».
        """
        brut = (self.sexe or '').strip()
        return {'M': 'Masculin', 'F': 'Féminin'}.get(
            brut.upper(), brut)

    @property
    def statut_libelle(self):
        """Statut enregistré, avec les anciens codes `1` / `0` traduits.

        Le statut est un texte libre en base (« AGENT », « EXTERNE », parfois
        « 1 » ou « 0 »). On n'invente rien : une valeur inconnue est rendue
        telle qu'elle est enregistrée.
        """
        brut = (self.statut or '').strip()
        return {'1': 'Agent', 'AGENT': 'Agent',
                '0': 'Externe', 'EXTERNE': 'Externe'}.get(
            brut.upper(), brut)

    @property
    def categorie_affichage(self):
        """Catégorie du patient, dans UNE seule règle pour tous les écrans.

        La catégorie de référence est `categorie_malade` (agent, privé,
        externe…). Les fiches plus anciennes n'en ont pas : on retombe alors
        sur le statut libre, qui porte déjà « Agent » / « Externe ». Aucune
        valeur n'est inventée.
        """
        if self.categorie_malade_id and self.categorie_malade:
            libelle = (self.categorie_malade.designation or '').strip()
            if libelle:
                return libelle
        return self.statut_libelle

    @property
    def etat_civil_code(self):
        """Code `C` / `M` attendu par le formulaire, quel que soit l'historique.

        Les anciennes fiches contiennent aussi les mots (« Célibataire »,
        « Marié ») : les convertir à l'AFFICHAGE évite de réécrire la base.
        """
        brut = (self.etat_civil or '').strip().upper()
        if brut.startswith('C'):
            return 'C'
        if brut.startswith('M'):
            return 'M'
        return ''

    @property
    def etat_civil_libelle(self):
        return {'C': 'Célibataire', 'M': 'Marié(e)'}.get(
            self.etat_civil_code, (self.etat_civil or '').strip())

    def identite(self):
        """LES INFORMATIONS D'IDENTIFICATION, dans une forme unique.

        Cette méthode est la SOURCE des API et des bandeaux : aucun écran ne
        recompose une identité à partir de champs lus séparément, et deux
        interfaces ne peuvent donc pas afficher deux valeurs différentes pour
        le même patient.

        `numero` est le numéro de dossier. Il vit historiquement dans
        `Patient.email` (voir `create_patient`) — c'est une donnée
        d'identification, pas une adresse électronique, et l'API la nomme
        désormais correctement.
        """
        return {
            'id': self.pk,
            'nom': self.nom or '',
            'sexe': (self.sexe or '').strip().upper(),
            'sexe_libelle': self.sexe_libelle,
            'statut': self.statut or '',
            'statut_libelle': self.statut_libelle,
            'date_nais': self.date_nais or '',
            'etat_civil': self.etat_civil_code,
            'etat_civil_libelle': self.etat_civil_libelle,
            'telephone': self.telephone or '',
            'adresse': self.adresse_complete,
            'numero': (self.email or '').strip(),
            'profession': self.profession or '',
            'groupe_sanguin': self.get_groupe_sanguin_display() or '',
            'categorie': (self.categorie_malade.designation
                          if self.categorie_malade else ''),
        }

    @property
    def dernier_passage(self):
        """Dernière venue connue de ce patient, toutes consultations confondues.

        `Patient.date` et `Patient.heure_arrivee` datent de l'ENREGISTREMENT du
        patient et ne sont jamais réécrites : un patient qui revient plusieurs
        fois garde la date de sa première inscription. Pour savoir quand il est
        réellement venu, c'est le passage qu'il faut lire.

        `nulls_last=True` sur l'heure : en tri descendant PostgreSQL place les
        NULL EN PREMIER, et une heure inconnue passerait pour la plus récente.
        """
        return self.passages.order_by(
            F('date_arrivee').desc(nulls_last=True),
            F('heure_arrivee').desc(nulls_last=True),
            F('id').desc()).first()

class MedecinQuerySet(models.QuerySet):
    """« Qui est médecin » et « qui est établissement » — définis UNE fois.

    Un hôpital EST une ligne `Medecin` de spécialité `HOPITAL` : il n'existe pas
    de modèle `Hopital`, et il n'y en a pas besoin. Mais cette convention n'était
    écrite NULLE PART — chaque écran la réécrivait à sa façon, ou l'oubliait.
    D'où le défaut constaté : les hôpitaux apparaissaient dans les listes de
    médecins, y compris dans le champ « Médecin destinataire » d'un transfert.

    Ces deux méthodes sont désormais la SEULE définition de la règle :

        Medecin.objects.internes()        -> les praticiens du centre
        Medecin.objects.etablissements()  -> les établissements extérieurs

    Un écran qui liste des médecins appelle `internes()`, un écran qui liste des
    établissements appelle `etablissements()`. Le jour où un second type
    d'établissement apparaîtra, la règle se corrigera ICI et nulle part ailleurs.

    `NULL` COMPTE COMME MÉDECIN, et c'est délibéré : les fiches antérieures à la
    spécialité n'en portent pas, et ce sont des praticiens du centre. Les exclure
    les ferait disparaître des écrans où elles figurent aujourd'hui — une
    régression silencieuse au moment du déploiement.

    La comparaison est INSENSIBLE À LA CASSE : la valeur vient d'un `choices`,
    que la base n'applique pas — « Hopital » saisi à la main doit être reconnu
    comme un hôpital, sinon il réapparaîtrait dans la liste des médecins.
    """

    def internes(self):
        return self.exclude(Specialite__iexact='HOPITAL')

    def etablissements(self):
        return self.filter(Specialite__iexact='HOPITAL')


class Medecin(TimespantedModel):
    Nom = models.CharField(max_length=100, blank=True, null=True)
    Specialite = models.CharField(max_length=100,choices=specialite, blank=True, null=True)
    grade = models.CharField(max_length=100, blank=True, null=True)
    fonction = models.CharField(max_length=100, blank=True, null=True)
    # NUMÉRO D'ORDRE DU MÉDECIN : son immatriculation à l'Ordre des médecins.
    #
    # C'est une DONNÉE D'IDENTIFICATION, et non un numéro de séquence : elle
    # appartient au praticien et le suit d'un établissement à l'autre. D'où un
    # TEXTE — les numéros réels portent des lettres, des tirets et des zéros de
    # tête, qu'un entier perdrait (« 0012/A » deviendrait 12).
    #
    # Nullable et sans valeur par défaut : les fiches déjà enregistrées n'en ont
    # pas, et la migration n'a rien à inventer.
    numero_ordre = models.CharField(max_length=50, blank=True, null=True,
                                    verbose_name="Numéro d'ordre")
    # SIGNATURE DU PRATICIEN, sous forme d'image (tâche 124).
    #
    # ELLE APPARTIENT À LA FICHE `Medecin` : chaque praticien signe avec la
    # sienne, et le certificat affiche celle du médecin qui l'a effectivement
    # établi (`_medecin_du_certificat`). Aucun doublon sur le compte : la fiche
    # est justement ce qui identifie le praticien dans les documents.
    #
    # NULLABLE ET SANS DÉFAUT, comme le logo de la société : les fiches
    # existantes restent valides, et un certificat s'imprime sans image
    # lorsqu'elle n'a pas encore été téléversée. Elle est enregistrée UNE fois
    # ici, jamais redemandée à la délivrance d'un certificat.
    signature = models.ImageField(upload_to='signatures/', blank=True, null=True,
                                  verbose_name="Signature")
    statue = models.BooleanField(default=True, verbose_name="Actif")
    # SUPERVISION (tâche 65) : ce praticien peut consulter les données médicales
    # de TOUS les médecins de sa succursale — et en LECTURE SEULE.
    #
    # UN CHAMP SUR LA FICHE, ET NON UN DRAPEAU DU COMPTE. `is_staff` était le
    # candidat évident, et il est faux dans les deux sens : en base,
    # `prod_medecin` est un médecin SANS `is_staff`, tandis que `reception`,
    # `affectation`, `infirmier` et `testuser` sont `is_staff` SANS fiche
    # médecin. Autoriser sur `is_staff` aurait donc ouvert toutes les données
    # médicales à quatre non-médecins, et l'aurait refusée au praticien.
    #
    # `default=False` : au déploiement, AUCUNE fiche existante ne devient
    # superviseur. La migration n'ajoute que la colonne, elle ne réécrit rien.
    superviseur = models.BooleanField(
        default=False, verbose_name="Superviseur",
        help_text="Consulte les données médicales de tous les médecins de sa "
                  "succursale, en lecture seule.")
    adresse = models.CharField(max_length=100, blank=True, null=True)
    telephone = models.CharField(max_length=100, blank=True, null=True)
    email = models.CharField(max_length=100, blank=True, null=True)
    
    # Capacity management fields
    daily_quota = models.PositiveIntegerField(
        default=20, 
        verbose_name="Quota quotidien de consultations",
        help_text="Nombre maximum de consultations par jour"
    )
    work_hours_start = models.TimeField(
        default='08:00', 
        verbose_name="Heure de début de travail",
        help_text="Heure de début des consultations"
    )
    work_hours_end = models.TimeField(
        default='17:00', 
        verbose_name="Heure de fin de travail",
        help_text="Heure de fin des consultations"
    )
    work_days = models.CharField(
        max_length=7, 
        default='12345', 
        verbose_name="Jours de travail",
        help_text="Chiffres représentant les jours (1=Lundi, 2=Mardi, ..., 7=Dimanche)"
    )
    
    # Manager DÉDIÉ : il conserve tout `SirccussalManager` (`for_sirccussal`,
    # `for_user_sirccussal`) et y ajoute `internes()` / `etablissements()`.
    #
    # Déclaré ICI et non sur le modèle abstrait : « interne » et « établissement »
    # ne veulent rien dire pour un Patient ou une Consultation, et les exposer
    # partout inviterait à s'en servir là où la question ne se pose pas.
    #
    # Un manager ne produit pas de migration (`use_in_migrations` est faux par
    # défaut) : cette ligne ne touche ni le schéma, ni les données.
    objects = SirccussalManager.from_queryset(MedecinQuerySet)()

    class Meta:
        verbose_name = "Médecin"
        verbose_name_plural = "Médecins"
        indexes = [
            models.Index(fields=['sirccussal', 'Nom']),
            models.Index(fields=['sirccussal', 'Specialite']),
        ]

    def __str__(self):
        return f"Dr. {self.Nom} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"

    @property
    def specialite_affichee(self):
        """La qualification LISIBLE d'un praticien, pour les listes déroulantes.

        `Specialite` ne dit que `HOPITAL` ou `MEDICAL` : c'est un TYPE — praticien
        du centre, ou établissement extérieur — et non une spécialité clinique.
        L'afficher seul collerait la mention « MEDICAL » à tous les médecins, ce
        qui n'apprend rien à qui doit en choisir un.

        La vraie qualification vit dans `grade` (« Pédiatre ») et, à défaut, dans
        `fonction`. On rend donc la première des deux qui est renseignée, et on
        ne retombe sur `Specialite` que si les deux sont vides — sinon un
        praticien n'apparaîtrait qu'avec son nom, sans rien qui le distingue de
        ses confrères dans la liste.

        `.strip()` : ces champs sont souvent renseignés à la chaîne VIDE plutôt
        qu'à NULL (constaté en base), et `'' or x` rend bien `x`.
        """
        return ((self.grade or '').strip()
                or (self.fonction or '').strip()
                or (self.Specialite or '').strip())

    def is_working_day(self, date):
        """Vérifie si le médecin travaille le jour spécifié"""
        # 0=Lundi, 1=Mardi, ..., 6=Dimanche
        day_number = date.weekday() + 1  # Convertir en 1-7 (1=Lundi)
        return str(day_number) in self.work_days
    
    def get_consultations_count_for_date(self, date):
        """Retourne le nombre de consultations pour une date donnée"""
        return Consultation.objects.filter(
            medecin=self,
            created_at__date=date,
            sirccussal=self.sirccussal
        ).count()
    
    def is_at_capacity(self, date):
        """Vérifie si le médecin a atteint son quota pour la date donnée"""
        return self.get_consultations_count_for_date(date) >= self.daily_quota
    
    def get_available_slots_for_date(self, date):
        """Retourne le nombre de créneaux disponibles pour une date donnée"""
        if not self.is_working_day(date):
            return 0
        consultations_count = self.get_consultations_count_for_date(date)
        return max(0, self.daily_quota - consultations_count)
    
    def get_availability_status(self, date):
        """Retourne le statut de disponibilité pour une date donnée"""
        if not self.is_working_day(date):
            return {
                'available': False,
                'reason': 'Jour non travaillé',
                'slots_remaining': 0
            }
        
        slots_remaining = self.get_available_slots_for_date(date)
        if slots_remaining == 0:
            return {
                'available': False,
                'reason': 'Quota atteint',
                'slots_remaining': 0
            }
        
        return {
            'available': True,
            'reason': 'Disponible',
            'slots_remaining': slots_remaining,
            'work_hours': {
                'start': self.work_hours_start.strftime('%H:%M'),
                'end': self.work_hours_end.strftime('%H:%M')
            }
        }

def fiche_est_valide(valeur):
    """Un numéro de fiche n'est ni un nom, ni un e-mail, ni un texte libre."""
    texte = str(valeur or '').strip()
    if not texte or '@' in texte:
        return False
    if any(caractere.isspace() for caractere in texte):
        return False
    return any(caractere.isdigit() for caractere in texte)


class Consultation(TimespantedModel):
    numeFiche = models.CharField(max_length=50, blank=True, null=True, verbose_name="Numéro Fiche")
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL, null=True, blank=True)
    medecin = models.ForeignKey(Medecin, on_delete=models.SET_NULL, null=True)
    # SERVICE DE SOINS DE L'ÉPISODE (tâche 66, §1). Saisi à la CRÉATION de la
    # consultation, il dit pour quel service ce dossier a été ouvert. Il ne se
    # réécrit pas au retour du patient — un passage ultérieur porte le sien, et
    # l'épisode garde la trace de son motif d'ouverture.
    #
    # `SET_NULL` et `null=True`, comme les autres liens ajoutés après coup : les
    # dossiers antérieurs restent valides, sans valeur inventée, et la migration
    # ne remplit rien.
    service_soin = models.ForeignKey('ServiceSoin', on_delete=models.SET_NULL,
                                     null=True, blank=True,
                                     related_name='consultations',
                                     verbose_name="Service de soins")
    temperature = models.CharField(max_length=50, blank=True, null=True, verbose_name="Température")
    tention = models.CharField(max_length=50, blank=True, null=True, verbose_name="Tension")
    poids = models.CharField(max_length=50, blank=True, null=True, verbose_name="Poids")
    taille = models.CharField(max_length=50, blank=True, null=True, verbose_name="Taille")
    pouls = models.CharField(max_length=50, blank=True, null=True, verbose_name="Pouls (bpm)")
    saturation = models.CharField(max_length=50, blank=True, null=True, verbose_name="Saturation en oxygène (SpO₂)")
    frequence_respiratoire = models.CharField(max_length=50, blank=True, null=True, verbose_name="Fréquence respiratoire (FR)")
    etat_general = models.CharField(max_length=250, blank=True, null=True, verbose_name="État général")
    niveau_urgence = models.CharField(max_length=10, choices=niveau_urgence, blank=True, null=True,
                                      default='FAIBLE', verbose_name="Niveau d'urgence")
    niveau_douleur = models.CharField(max_length=20, blank=True, null=True, verbose_name="Niveau de douleur")
    infirmiere = models.ForeignKey('parametrage.CustomUser', on_delete=models.SET_NULL,
                                   null=True, blank=True, verbose_name="Infirmière",
                                   related_name='consultations_infirmiere')
    statut = models.CharField(max_length=10, choices=statut_consultation,
                              default='EN_COURS', verbose_name="Statut")
    # Clôture explicite : jusqu'ici la consultation ne se terminait qu'en validant
    # TOUTES ses étapes, ce qui laissait ouvertes pour toujours celles qu'un
    # médecin n'achevait pas. Ces trois champs tracent qui a clôturé, quand, et
    # pourquoi — le motif n'est obligatoire que pour une clôture faite par la
    # réception, qui doit justifier le nettoyage d'un dossier qu'elle n'a pas suivi.
    cloture_par = models.ForeignKey('parametrage.CustomUser', on_delete=models.SET_NULL,
                                    null=True, blank=True, related_name='+',
                                    verbose_name="Clôturée par")
    date_cloture = models.DateTimeField(null=True, blank=True, verbose_name="Date de clôture")
    motif_cloture = models.CharField(max_length=250, blank=True, null=True,
                                     verbose_name="Motif de clôture")
    # CONSULTATION PRÉCÉDENTE : le lien d'un dossier au dossier qui l'a précédé.
    #
    # Il manquait, et son absence obligeait à choisir entre deux mauvaises
    # solutions quand un patient revenait après la clôture : rouvrir l'ancien
    # dossier (ce qui mélange deux épisodes distincts dans une même chronologie),
    # ou repartir de zéro sans aucun lien (le nouveau dossier perdait toute
    # continuité — impossible de retrouver ce qui avait été fait avant).
    #
    # Chaque consultation garde SES données : on ne recopie rien. Seul le lien
    # est conservé, et il permet de remonter la chaîne :
    #
    #     Consultation 1  ->  Consultation 2  ->  Consultation 3
    #       `parent`            `parent`
    #
    # `SET_NULL` et non `CASCADE` : supprimer un dossier ancien ne doit jamais
    # emporter les dossiers qui en descendent — l'historique du patient n'est pas
    # une hiérarchie dont une pièce manquante invaliderait le reste.
    parent = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True,
                               related_name='suivantes',
                               verbose_name="Consultation précédente",
                               help_text="Dossier dont celui-ci découle. Vide pour une "
                                         "première consultation.")

    class Meta:
        verbose_name = "Consultation"
        verbose_name_plural = "Consultations"
        indexes = [
            models.Index(fields=['sirccussal', 'patient']),
            models.Index(fields=['sirccussal', 'medecin']),
            models.Index(fields=['sirccussal', 'created_at']),
            # TÂCHE 142 — file d'évolution : succursale + statut, triée par date.
            # La pagination offset et la recherche serveur filtrent sur ces trois
            # colonnes ; l'index évite un tri complet de la table.
            models.Index(fields=['sirccussal', 'statut', 'created_at']),
        ]

    def __str__(self):
        return f"Consultation {self.patient.nom if self.patient else 'N/A'} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"

    @property
    def etapes_faites(self):
        """Nombre d'étapes terminées et total, pour l'avancement affiché."""
        etapes = self.consultationetape_set.all()
        return etapes.filter(statut='TERMINEE').count(), etapes.count()

    @property
    def dernier_passage(self):
        """Dernière venue physique du patient dans cet épisode.

        Tri DESCENDANT explicite, avec `nulls_last=True` sur l'heure : en
        descendant PostgreSQL met les NULL EN PREMIER, et une heure absente
        serait alors prise pour la plus récente. Une heure NULL veut dire
        « inconnue », donc antérieure aux heures connues du même jour.
        """
        return self.passages.order_by(
            F('date_arrivee').desc(nulls_last=True),
            F('heure_arrivee').desc(nulls_last=True),
            F('id').desc()).first()

    @property
    def parcours_medecine_travail(self):
        """« APTITUDE », « TRAVAIL » ou chaîne vide — même règle que les vues.

        Le service peut être porté par l'ÉPISODE ou par une VENUE.
        """
        from .classification_services import parcours_consultation
        return parcours_consultation(self)

    @property
    def medecin_du_jour(self):
        """Médecin de RÉFÉRENCE de l'épisode, pour l'affichage opérationnel.

        La règle métier est : c'est le DERNIER PASSAGE enregistré qui dit qui
        suit le patient aujourd'hui. Un patient réorienté du Dr X vers le Dr Y
        doit disparaître de l'espace de X et apparaître dans celui de Y, sans
        qu'aucune affectation passée soit effacée — l'historique reste
        intégralement dans `passages`.

        On cherche donc le dernier passage qui PORTE UN MÉDECIN, et non
        simplement le dernier passage : un retour peut n'être qu'un passage de
        soins affecté à une infirmière (`Passage.medecin` NULL). Un tel passage
        ne désigne aucun médecin nouveau, il ne doit donc pas retirer le patient
        à celui qui le suivait — `InsertDate` laissait pourtant
        `Consultation.medecin` à NULL dans ce cas, et le patient disparaissait
        de l'espace Consultation ET de l'espace Traitements.

        Repli final sur `self.medecin` : couvre les épisodes antérieurs aux
        passages rattrapés en base, et le cas d'un épisode créé sans venue
        enregistrée.

        Lecture du `prefetch` quand l'appelant l'a demandé (les écrans qui
        affichent une LISTE de consultations le font) : sans cela, une requête
        par ligne.
        """
        passages = list(self.passages.all())
        for passage in reversed(passages):
            if passage.medecin_id:
                return passage.medecin
        return self.medecin


    @property
    def numero_fiche_affiche(self):
        """Fiche affichable : celle du patient, jamais un nom ou un e-mail."""
        valeur = (self.numeFiche or '').strip()
        if fiche_est_valide(valeur):
            return valeur
        if self.patient:
            email = (self.patient.email or '').strip()
            if fiche_est_valide(email):
                return email
        return 'FICHE-%s' % self.patient_id if self.patient_id else '—'


class MotifPassage(TimespantedModel):
    """Référentiel des motifs de passage : « pourquoi le patient revient-il ? ».

    Un passage est une venue physique pendant un épisode de soin (une
    `Consultation`). Le motif dit ce qui l'amène CE jour-là, sans toucher à la
    plainte initiale, qui reste portée par le patient (`Patient.plainte`).
    """
    code = models.CharField(max_length=50, blank=True, null=True, verbose_name="Code")
    designation = models.CharField(max_length=150, blank=True, null=True, verbose_name="Désignation")
    description = models.TextField(blank=True, null=True, verbose_name="Description")
    ordre = models.PositiveIntegerField(default=0, verbose_name="Ordre")
    actif = models.BooleanField(default=True, verbose_name="Actif")
    # SERVICES CONCERNÉS (tâche 117, phase 3) — VIDE = « TOUS ».
    #
    # Un motif peut désormais n'avoir de sens que pour certains services :
    # « Embauche » ou « Reprise » relèvent de la médecine du travail, pas d'une
    # consultation de pédiatrie. La relation est ManyToMany parce qu'un même
    # motif peut servir plusieurs services, et parce qu'aucun motif existant ne
    # doit être rattaché de force : une liste VIDE garde le comportement actuel
    # (le motif reste proposé partout).
    services = models.ManyToManyField(
        'ServiceSoin', blank=True, related_name='motifs_passage',
        verbose_name="Services concernés",
        help_text="Laisser vide pour proposer ce motif dans tous les services.")

    class Meta:
        verbose_name = "Motif de passage"
        verbose_name_plural = "Motifs de passage"
        ordering = ['ordre', 'id']
        indexes = [
            models.Index(fields=['sirccussal', 'designation']),
        ]
        # TÂCHE 140 — AUCUN MOTIF NE PARTAGE SON CODE AVEC UN AUTRE.
        # Contrainte FONCTIONNELLE (insensible à la casse). PostgreSQL autorise
        # plusieurs NULL : les motifs historiques sans code restent valides.
        constraints = [
            models.UniqueConstraint(Lower('code'),
                                    name='motifpassage_code_unique'),
        ]

    def __str__(self):
        return f"{self.designation or self.code or 'Motif'} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"


STATUTS_VENUE = (
    ('ARRIVEE', 'Arrivée'),
    ('A_ORIENTER', 'À orienter'),
    ('EN_ATTENTE_CAISSE', 'En attente de caisse'),
    ('AUTORISEE', 'Autorisée'),
    ('EN_SERVICE', 'En service'),
    ('TERMINEE', 'Terminée'),
    ('ANNULEE', 'Annulée'),
)
TYPES_VENUE = (
    ('CONSULTATION', 'Consultation'),
    ('EXAMEN', 'Examen'),
    ('PHARMACIE', 'Pharmacie'),
    ('PRELEVEMENT', 'Prélèvement'),
    ('SOINS', 'Soins'),
    ('RESULTATS', 'Récupération de résultats'),
    ('HOSPITALISATION', 'Hospitalisation'),
)

class Passage(TimespantedModel):
    """Une VENUE du patient pendant un épisode de soin.

    Une consultation représente un épisode médical ouvert ; un passage représente
    une nouvelle venue physique pendant cet épisode. Un patient qui revient
    chercher ses résultats n'ouvre donc pas un nouvel épisode : on ajoute un
    passage à celui en cours. Une nouvelle consultation n'est créée que
    lorsqu'aucune n'est encore ouverte (voir `InsertDate`).

    Les signes vitaux sont portés ICI, et non plus seulement par la consultation :
    une tension prise au retour appartient à cette venue-là. Ceux de la
    consultation restent ceux du premier passage, ce qui évite d'écraser
    l'historique — l'écran du médecin affiche les constantes du dernier passage
    qui en a, avec repli sur celles de la consultation.
    """
    consultation = models.ForeignKey(Consultation, on_delete=models.CASCADE,
                                     related_name='passages', verbose_name="Consultation")
    # RENDEZ-VOUS D'ORIGINE (tâche rendez-vous, étape 3). Quand la réception
    # affecte un rendez-vous, la VENUE créée reste un `Passage` ordinaire : elle
    # porte seulement ce lien, ce qui évite un second circuit d'affectation et
    # permet de retrouver la venue depuis le rendez-vous (et réciproquement).
    rendez_vous = models.ForeignKey('RendezVous', on_delete=models.SET_NULL,
                                    null=True, blank=True,
                                    related_name='passages',
                                    verbose_name="Rendez-vous d'origine")
    # Dénormalisé à dessein : `Consultation.patient` est SET_NULL, donc nullable,
    # alors que les listes de la réception interrogent par patient et par date.
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='passages', verbose_name="Patient")
    motif = models.ForeignKey(MotifPassage, on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='passages', verbose_name="Motif du passage")
    # PLAINTE PRINCIPALE DE CETTE VENUE (tâche 116, §1).
    #
    # ELLE APPARTIENT AU PASSAGE, ET NON AU PATIENT. `Patient.plainte` existe
    # déjà — c'est la plainte INITIALE de l'épisode, saisie à l'accueil et qui ne
    # bouge plus. Celle-ci décrit la raison de VENIR à CETTE venue : un patient
    # suivi pour hypertension peut revenir pour une toux, et cette toux ne doit
    # ni écraser la plainte d'origine, ni être attribuée à une autre visite.
    #
    # ELLE NE REMPLACE PAS `motif` (tâche 116, §1 : « Ne pas ... remplacer le
    # motif existant »). Les deux coexistent et disent deux choses différentes :
    # le motif est un choix du RÉFÉRENTIEL (`MotifPassage`, « Consultation »,
    # « Contrôle »…), la plainte est le TEXTE du patient.
    #
    # NULLABLE, comme tout ce qui est ajouté après coup : les passages
    # antérieurs n'en ont pas, et la tâche demande qu'ils « continuent à
    # fonctionner normalement ». Aucune valeur n'est inventée.
    plainte = models.TextField(blank=True, null=True, verbose_name="Plainte principale")
    # PRÉCISION DU MOTIF « AUTRE » (tâche 117, phase 3). Le référentiel ne peut
    # pas énumérer tous les cas ; « Autre » ouvre un champ libre, et cette
    # précision appartient à la VENUE, comme le motif — elle n'est pas recopiée
    # sur la consultation. Nullable : les passages antérieurs restent valides.
    motif_precision = models.CharField(max_length=250, blank=True, null=True,
                                       verbose_name="Précision du motif")
    date_arrivee = models.DateField(default=timezone.now, verbose_name="Date d'arrivée")
    heure_arrivee = models.TimeField(null=True, blank=True, verbose_name="Heure d'arrivée")
    # Qui a reçu le patient à CETTE venue. La consultation garde l'affectation
    # courante, que lisent les listes de travail et les quotas.
    medecin = models.ForeignKey(Medecin, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='passages', verbose_name="Médecin")
    infirmiere = models.ForeignKey('parametrage.CustomUser', on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name='passages_infirmiere',
                                   verbose_name="Infirmière")
    # SERVICE DE SOINS DE CETTE VENUE (tâche 66, §1). Même logique que
    # `Passage.medecin` : ce qui vaut pour la venue vaut ICI, et non sur la
    # consultation — un patient qui revient pour un autre service doit laisser
    # deux traces distinctes, sans que la première soit réécrite.
    service_soin = models.ForeignKey('ServiceSoin', on_delete=models.SET_NULL,
                                     null=True, blank=True,
                                     related_name='passages',
                                     verbose_name="Service de soins")
    temperature = models.CharField(max_length=50, blank=True, null=True)
    tention = models.CharField(max_length=50, blank=True, null=True, verbose_name="Tension")
    poids = models.CharField(max_length=50, blank=True, null=True)
    taille = models.CharField(max_length=50, blank=True, null=True)
    pouls = models.CharField(max_length=50, blank=True, null=True)
    saturation = models.CharField(max_length=50, blank=True, null=True,
                                  verbose_name="Saturation en oxygène (SpO₂)")
    frequence_respiratoire = models.CharField(max_length=50, blank=True, null=True,
                                             verbose_name="Fréquence respiratoire (FR)")
    etat_general = models.CharField(max_length=250, blank=True, null=True)
    niveau_douleur = models.CharField(max_length=20, blank=True, null=True)
    niveau_urgence = models.CharField(max_length=10, choices=niveau_urgence,
                                      default='FAIBLE')
    # ---- VENUE / FACTURATION CENTRALISÉE (MEDIFLOW) --------------------
    numero_venue = models.CharField(max_length=40, unique=True, blank=True,
                                    null=True, verbose_name="Numéro de venue")
    statut_venue = models.CharField(max_length=20, choices=STATUTS_VENUE,
                                    default='ARRIVEE', verbose_name="Statut de la venue")
    triage_confirme = models.BooleanField(default=False, verbose_name="Triage confirmé")
    date_triage = models.DateTimeField(null=True, blank=True, verbose_name="Date de confirmation du triage")
    type_venue = models.CharField(max_length=20, choices=TYPES_VENUE,
                                  default='CONSULTATION', verbose_name="Type de venue")
    service_destination = models.ForeignKey(
        'ServiceSoin', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='passages_destination', verbose_name="Service destinataire")

    def save(self, *args, **kwargs):
        if not self.numero_venue:
            self.numero_venue = 'VEN-%s-%s' % (
                timezone.now().strftime('%y%m%d'), uuid.uuid4().hex[:8].upper())
        super().save(*args, **kwargs)

    class Meta:
        verbose_name = "Passage patient"
        verbose_name_plural = "Passages patient"
        # `heure_arrivee` peut être NULL (les passages créés par la migration de
        # rattrapage n'ont pas d'heure, `Patient.heure_arrivee` étant presque
        # toujours vide). Or PostgreSQL place les NULL EN DERNIER en tri
        # croissant : le premier passage se retrouvait donc après les suivants,
        # et « le dernier passage » désignait la consultation initiale.
        #
        # Une heure absente veut dire « on ne sait pas à quelle heure », donc
        # AVANT les heures connues du même jour : `nulls_first=True`.
        ordering = [
            F('date_arrivee').asc(),
            F('heure_arrivee').asc(nulls_first=True),
            F('id').asc(),
        ]
        indexes = [
            models.Index(fields=['sirccussal', 'patient', 'date_arrivee']),
            models.Index(fields=['consultation', 'id']),
        ]

    def __str__(self):
        quand = self.date_arrivee or '—'
        motif = self.motif.designation if self.motif else 'sans motif'
        return f"Passage {quand} ({motif}) - {self.patient.nom if self.patient else 'N/A'}"

    # Valeurs que le formulaire de réception envoie quand RIEN n'a été saisi.
    # Température, tension et poids y sont `required` avec `value="0"` : un
    # formulaire jamais touché transmet donc littéralement « 0 ». Compter ces
    # zéros comme des constantes faisait passer un passage vide pour un passage
    # renseigné, et masquait à l'écran les vraies constantes du passage initial.
    #
    # `niveau_douleur` en est volontairement EXCLU : « 0 » y est une valeur
    # clinique parfaitement valide (échelle EVA, aucune douleur).
    CONSTANTES_PLACEHOLDER = frozenset(('0', '0.0', '0,0', '0/0'))

    def a_des_constantes(self):
        """Vrai si ce passage porte des signes vitaux réels.

        Sert au repli de l'écran médecin : un passage de retour peut n'avoir
        aucune constante ressaisie, et on affiche alors celles du passage
        précédent.

        « Réels » exclut les marqueurs du formulaire laissé vide (voir
        `CONSTANTES_PLACEHOLDER`) : sans cela, tout passage créé par la
        réception portait des constantes à 0 et le repli ne se déclenchait plus.
        """
        for champ in ('temperature', 'tention', 'poids', 'taille', 'pouls', 'saturation',
                      'frequence_respiratoire', 'etat_general', 'niveau_douleur'):
            valeur = (getattr(self, champ) or '')
            if not str(valeur).strip():
                continue
            if (champ in ('temperature', 'tention', 'poids')
                    and str(valeur).strip() in self.CONSTANTES_PLACEHOLDER):
                continue
            return True
        return False


class ModificationPassage(TimespantedModel):
    """TRAÇABILITÉ d'une correction d'affectation faite par le Triage (tâche 143).

    Une affectation est un `Passage` : il porte le service destinataire, le
    motif de la venue et le praticien affecté. Tant que la consultation n'a pas
    commencé, le Triage peut corriger ces informations — mais une correction
    médicale ou opérationnelle ne doit jamais être silencieuse. Chaque
    modification laisse donc une ligne AVANT/APRÈS.

    POURQUOI UNE TABLE ET NON UN JOURNAL JSON. Les quatre valeurs comparées
    (service, motif, médecin, infirmière) sont des clés étrangères : les écrire
    en clair permet de répondre directement à « quelles affectations sont
    passées au service X ? », sans décoder un texte. `user` et `created_at`,
    hérités de `TimespantedModel`, portent QUI a corrigé et QUAND.

    `SET_NULL` partout : supprimer un service ou un motif du référentiel ne
    doit pas effacer la trace d'une affectation passée.
    """

    passage = models.ForeignKey(
        Passage, on_delete=models.CASCADE,
        related_name='modifications', verbose_name="Affectation (passage)")
    ACTION_CHOICES = (
        ('ORIENTATION', 'Orientation initiale'),
        ('COMPLEMENT', "Complément d'informations"),
        ('MODIFICATION', 'Modification'),
    )
    action = models.CharField(max_length=20, choices=ACTION_CHOICES,
                              default='MODIFICATION', verbose_name="Action")
    details = models.JSONField(default=dict, blank=True,
                               verbose_name="Champs modifiés (ancienne / nouvelle valeur)")
    ancien_service = models.ForeignKey(
        'ServiceSoin', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Ancien service")
    nouveau_service = models.ForeignKey(
        'ServiceSoin', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Nouveau service")
    ancien_motif = models.ForeignKey(
        MotifPassage, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Ancien motif")
    nouveau_motif = models.ForeignKey(
        MotifPassage, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Nouveau motif")
    ancien_medecin = models.ForeignKey(
        Medecin, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Ancien médecin")
    nouveau_medecin = models.ForeignKey(
        Medecin, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Nouveau médecin")
    ancien_infirmiere = models.ForeignKey(
        CustomUser, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Ancienne infirmière")
    nouveau_infirmiere = models.ForeignKey(
        CustomUser, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Nouvelle infirmière")

    class Meta:
        verbose_name = "Modification d'affectation"
        verbose_name_plural = "Modifications d'affectation"
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['passage', 'created_at']),
        ]

    def __str__(self):
        return ('Affectation %s : %s -> %s'
                % (self.passage_id,
                   self.ancien_service or '—',
                   self.nouveau_service or '—'))


class MesureSignesVitaux(TimespantedModel):
    """UNE mesure de signes vitaux, datée — la feuille de surveillance.

    POURQUOI UNE SECONDE TABLE, ALORS QUE `Passage` PORTE DÉJÀ LES CONSTANTES.

    `Passage` décrit une VENUE, et une venue appartient toujours à un épisode
    (`Passage.consultation` est `CASCADE` et non nullable). Enregistrer des
    constantes y oblige donc à ouvrir une consultation et à désigner un médecin,
    alors que c'est l'INFIRMIÈRE qui les relève — un patient venu uniquement
    pour une surveillance n'avait aucun moyen d'être suivi.

    Cette table porte la même nomenclature (mêmes noms de champs, mêmes
    libellés), mais ses relations sont TOUTES facultatives : `passage`,
    `consultation` et `medecin` peuvent rester NULL. Une mesure peut donc être :

      * le reflet d'une venue  — `passage` renseigné, `origine='PASSAGE'` ;
      * une mesure autonome    — `passage` NULL, `origine='INDEPENDANTE'`.

    `Passage` n'est PAS touché : ses constantes restent la source des écrans qui
    les lisent déjà, et aucune donnée de production n'est déplacée ni réécrite.
    La reprise des passages antérieurs (migration de données) ne fait qu'AJOUTER
    des lignes ici.

    LA COPIE DEPUIS UN PASSAGE EST AUTOMATIQUE (voir `signaux.py`) : c'est le
    seul moyen qu'aucun écran ne l'oublie. Elle est idempotente — une seule ligne
    par passage, garantie par `uniq_mesure_pour_passage`.

    PAS DE CHAMP « SIGNATURE ». La feuille imprimée porte une case vide que
    l'infirmière signe à la main : une signature numérisée ne se range pas dans
    une colonne de tableau, et l'imprimer n'aurait aucun sens.
    """
    ORIGINES = (
        ('PASSAGE', 'Relevé de passage'),
        ('INDEPENDANTE', 'Mesure indépendante'),
    )

    # Toutes facultatives : c'est ce qui autorise une mesure hors consultation.
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='mesures_signes_vitaux', verbose_name="Patient")
    passage = models.ForeignKey(Passage, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='mesures_signes_vitaux', verbose_name="Passage")
    consultation = models.ForeignKey(Consultation, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='mesures_signes_vitaux', verbose_name="Consultation")
    medecin = models.ForeignKey(Medecin, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='mesures_signes_vitaux', verbose_name="Médecin")
    infirmiere = models.ForeignKey('parametrage.CustomUser', on_delete=models.SET_NULL,
                                   null=True, blank=True,
                                   related_name='mesures_signes_vitaux',
                                   verbose_name="Nom infirmier")

    date = models.DateField(default=timezone.now, verbose_name="Date")
    heure = models.TimeField(null=True, blank=True, verbose_name="Heure")

    # Noms et libellés EXACTEMENT ceux de `Passage` : une constante doit se
    # nommer pareil partout, sinon elle devient introuvable d'un écran à l'autre.
    temperature = models.CharField(max_length=50, blank=True, null=True, verbose_name="To C")
    tention = models.CharField(max_length=50, blank=True, null=True, verbose_name="T.A mm/Hg")
    pouls = models.CharField(max_length=50, blank=True, null=True, verbose_name="Pouls b/m")
    frequence_respiratoire = models.CharField(max_length=50, blank=True, null=True,
                                              verbose_name="FR c/m")
    saturation = models.CharField(max_length=50, blank=True, null=True, verbose_name="SPO2 %")
    obs = models.TextField(blank=True, null=True, verbose_name="Observations")

    origine = models.CharField(max_length=15, choices=ORIGINES, default='PASSAGE',
                               verbose_name="Origine")

    class Meta:
        verbose_name = "Mesure des signes vitaux"
        verbose_name_plural = "Mesures des signes vitaux"
        # Ordre CHRONOLOGIQUE, comme `Passage` : une heure absente veut dire
        # « inconnue », donc AVANT les heures connues du même jour
        # (PostgreSQL place les NULL en dernier en tri croissant).
        ordering = [
            F('date').asc(),
            F('heure').asc(nulls_first=True),
            F('id').asc(),
        ]
        constraints = [
            # UNE SEULE ligne miroir par passage : la copie automatique peut
            # alors être rejouée sans jamais dupliquer une mesure. Les mesures
            # indépendantes (passage NULL) ne sont pas concernées — PostgreSQL
            # autorise plusieurs NULL dans un index unique, et la condition les
            # exclut de toute façon.
            models.UniqueConstraint(fields=['passage'], condition=models.Q(origine='PASSAGE'),
                                    name='uniq_mesure_pour_passage'),
        ]
        indexes = [
            models.Index(fields=['sirccussal', 'patient', 'date']),
            models.Index(fields=['patient', 'date']),
            models.Index(fields=['consultation', 'date']),
        ]

    def __str__(self):
        quand = self.date or '—'
        qui = self.patient.nom if self.patient else 'sans patient'
        return f"Mesure {quand} ({self.get_origine_display()}) - {qui}"

    @property
    def est_independante(self):
        """Vrai pour une mesure prise hors de toute consultation."""
        return self.passage_id is None and self.consultation_id is None


# ---------------------------------------------------------------------------
# « Qui voit ce patient aujourd'hui ? »
#
# Règle métier : c'est le DERNIER PASSAGE qui fait référence. Un patient
# réorienté du Dr X vers le Dr Y doit sortir de l'espace Consultation ET de
# l'espace Traitements de X, et entrer dans ceux de Y — sans qu'aucune
# affectation passée soit supprimée ni modifiée : l'historique des passages
# reste intégralement consultable.
#
# Ces trois fonctions sont la SEULE définition de cette règle. Toutes les
# listes de travail du médecin passent par elles, pour qu'aucun écran ne
# réponde autrement qu'un autre.
# ---------------------------------------------------------------------------

def _medecin_du_dernier_passage_sql(consultation_champ='pk'):
    """Sous-requête SQL : id du médecin du DERNIER passage qui en porte un.

    Un passage peut n'être qu'une venue de soins affectée à une infirmière
    (`Passage.medecin` NULL) : il ne désigne alors aucun médecin, et ne doit pas
    compter comme « le dernier passage » pour l'affectation. D'où le filtre
    `medecin__isnull=False` — c'est lui qui fait qu'un retour de soins ne retire
    pas le patient à son médecin.

    Tri DESCENDANT identique à `Consultation.dernier_passage` : `nulls_last=True`
    sur l'heure, car en descendant PostgreSQL place les NULL en PREMIER et une
    heure absente passerait pour la plus récente.

    `consultation_champ` : `pk` quand la requête porte sur `Consultation`
    elle-même, `consultation_id` quand elle porte sur une table rattachée
    (prescriptions, traitements infirmiers).
    """
    return Subquery(
        Passage.objects
        .filter(consultation=OuterRef(consultation_champ), medecin__isnull=False)
        .order_by(F('date_arrivee').desc(nulls_last=True),
                  F('heure_arrivee').desc(nulls_last=True),
                  F('id').desc())
        .values('medecin_id')[:1])


def est_medecin_superviseur(user):
    """Ce compte porte-t-il une fiche praticien marquée « superviseur » ? (tâche 65)

    SOURCE DE VÉRITÉ UNIQUE de la règle, et elle vit ICI plutôt que dans les
    vues parce que deux appelants en ont besoin sans pouvoir se rejoindre :

      * `CentreMedical.views` — qui garde les deux écrans de supervision ;
      * `stock.contexts.user_roles` — le processeur de contexte qui décide
        l'affichage du MENU, exécuté à CHAQUE page.

    Importer la couche de vues depuis un processeur de contexte tirerait
    ReportLab, JasperPy et tout le reste dans le rendu de chaque page. La règle
    est donc posée là où les deux peuvent la lire, et elle n'est écrite qu'une
    fois.

    Ne regarde QUE `Medecin.superviseur` : ni `is_staff`, ni les rôles, ni le
    poste — la raison est écrite sur le champ. Le superutilisateur n'est pas
    superviseur par définition : il garde ses propres accès, qui sont plus
    larges, et le droit de supervision reste ainsi accordé explicitement.
    """
    if user is None or not getattr(user, 'is_authenticated', False):
        return False
    return Medecin.objects.filter(user_id=user.id, superviseur=True).exists()


def avec_medecin_reference(qs):
    """Annote un queryset de CONSULTATIONS avec son médecin de référence.

    Le repli sur `Consultation.medecin` est INDISPENSABLE dans un cas précis :
    `InsertDate` remettait `Consultation.medecin` à NULL dès qu'un passage était
    affecté à une infirmière seule. Le patient disparaissait alors de l'espace
    Consultation ET de l'espace Traitements de son médecin. Le repli le lui rend
    — et couvre de même les épisodes antérieurs aux passages rattrapés en base.

    L'ANNOTATION sert au FILTRAGE, pas à l'affichage : la colonne « Médecin
    affecté » continue de lire `Consultation.medecin`, que `InsertDate` ne remet
    plus à NULL quand aucun médecin n'est désigné — les deux restent donc
    d'accord.
    """
    # `output_field` est OBLIGATOIRE : la sous-requête rend une clé primaire et
    # `F('medecin_id')` un ForeignKey, et Django refuse de fusionner deux types
    # différents. Les deux sont des identifiants entiers — on le lui dit.
    return qs.annotate(medecin_reference=Coalesce(
        _medecin_du_dernier_passage_sql('pk'), F('medecin_id'),
        output_field=models.IntegerField()))


def filtrer_par_medecin_reference(qs, medecin_id):
    """Restreint un queryset de CONSULTATIONS au médecin de référence.

    `medecin_id` : l'id de la fiche `Medecin`. Un appelant sans fiche médecin
    passe `None` et reçoit un queryset VIDE — jamais la liste complète, qui
    laisserait un compte sans fiche voir tous les patients du centre.
    """
    if medecin_id is None:
        return qs.none()
    return avec_medecin_reference(qs).filter(medecin_reference=medecin_id)


def consultations_du_medecin(medecin_id):
    """Sous-requête : consultations dont `medecin_id` est le médecin de référence.

    Sert aux tables RATTACHÉES à une consultation — prescriptions, traitements
    infirmiers — : elles n'ont pas de médecin propre à interroger, et une
    sous-requête les filtre sans jointure ni ligne dupliquée.
    """
    if medecin_id is None:
        return Consultation.objects.none().values('pk')
    return (avec_medecin_reference(Consultation.objects.all())
            .filter(medecin_reference=medecin_id)
            .values('pk'))


def patients_du_medecin(medecin_id):
    """Sous-requête : patients dont `medecin_id` est le médecin de référence.

    Jumelle de `consultations_du_medecin`, et pour la même raison : elle sert aux
    tables rattachées à une consultation, que l'on filtre par sous-requête plutôt
    que par jointure.

    Elle existe parce que l'historique d'un patient remonte TOUTES ses
    prescriptions — celles d'un confrère qui l'a repris, celles d'un épisode
    antérieur. Filtrer par les seules consultations du médecin ne le permettrait
    pas : il faut donc partir des PATIENTS. La règle de rattachement (le dernier
    passage portant un médecin) reste ainsi définie à un seul endroit,
    `avec_medecin_reference`, et non réécrite dans l'écran.

    Les consultations sans patient sont écartées : elles ne désignent personne,
    et un `NULL` dans la sous-requête ne ramènerait rien d'utile.
    """
    if medecin_id is None:
        return Consultation.objects.none().values('patient_id')
    return (avec_medecin_reference(Consultation.objects.all())
            .filter(medecin_reference=medecin_id)
            .exclude(patient__isnull=True)
            .values('patient_id'))


class ReouvertureConsultation(TimespantedModel):
    """Trace d'une RÉOUVERTURE de consultation clôturée.

    Une consultation clôturée refusait toute écriture (`_refus_si_cloturee`) :
    une clôture faite par erreur, ou décidée avant que le patient ne réclame un
    soin, condamnait l'épisode. La réouverture le remet en cours, avec tout ce
    qu'il portait — prescriptions, étapes déjà remplies ou non, passages — donc
    sans rien recréer ni ressaisir.

    La réouverture EFFACE les champs de clôture (`cloture_par`, `date_cloture`,
    `motif_cloture`) : une consultation EN_COURS qui garderait un « clôturée
    par » afficherait deux états contradictoires. Mais la clôture annulée était
    une décision, et une décision ne s'efface pas sans trace : elle est recopiée
    ici avant d'être retirée.

    `user` (hérité de `TimespantedModel`) porte l'AUTEUR de la réouverture ;
    `ancien_cloture_par` porte celui de la clôture annulée — ce sont deux
    personnes différentes dès qu'un superutilisateur répare le dossier d'un
    médecin absent.
    """

    consultation = models.ForeignKey(Consultation, on_delete=models.CASCADE,
                                     related_name='reouvertures',
                                     verbose_name="Consultation")
    motif = models.CharField(max_length=250, blank=True, null=True,
                             verbose_name="Motif de réouverture")
    # Copie des champs de clôture au moment où ils sont retirés.
    ancien_cloture_par = models.ForeignKey(
        CustomUser, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Clôture annulée : par")
    ancien_date_cloture = models.DateTimeField(null=True, blank=True,
                                               verbose_name="Clôture annulée : le")
    ancien_motif_cloture = models.CharField(max_length=250, blank=True, null=True,
                                            verbose_name="Clôture annulée : motif")

    class Meta:
        verbose_name = "Réouverture de consultation"
        verbose_name_plural = "Réouvertures de consultation"
        # La plus récente d'abord : un dossier rouvert plusieurs fois se lit du
        # dernier geste vers le plus ancien.
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['sirccussal', 'consultation']),
        ]

    def __str__(self):
        return (f"Réouverture {self.consultation_id} - "
                f"{self.consultation.patient.nom if self.consultation and self.consultation.patient else 'N/A'}")

class Contrat(TimespantedModel):
    """Référentiel des contrats rattachés aux catégories de malades."""
    code = models.CharField(max_length=100, blank=True, null=True, verbose_name="N° contrat")
    designation = models.CharField(max_length=150, blank=True, null=True, verbose_name="Désignation")

    class Meta:
        verbose_name = "Contrat"
        verbose_name_plural = "Contrats"
        indexes = [
            models.Index(fields=['sirccussal', 'designation']),
        ]

    def __str__(self):
        return f"{self.designation or self.code} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"

class Division(TimespantedModel):
    """Référentiel des divisions/structures auxquelles un malade peut être rattaché."""
    designation = models.CharField(max_length=150, blank=True, null=True, verbose_name="Désignation")

    class Meta:
        verbose_name = "Division"
        verbose_name_plural = "Divisions"
        indexes = [
            models.Index(fields=['sirccussal', 'designation']),
        ]

    def __str__(self):
        return f"{self.designation} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"

class CategorieMalade(TimespantedModel):
    """Référentiel des types/catégories de malades (Patient externe, Personnel, Entreprise…)."""
    designation = models.CharField(max_length=150, blank=True, null=True, verbose_name="Désignation")
    statut = models.CharField(max_length=20, choices=statut_categorie, blank=True, null=True, verbose_name="Statut")
    contrat = models.ForeignKey(Contrat, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Contrat")
    division = models.ForeignKey(Division, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Division")
    actif = models.BooleanField(default=True, verbose_name="Actif")

    class Meta:
        verbose_name = "Catégorie malade"
        verbose_name_plural = "Catégories malades"
        indexes = [
            models.Index(fields=['sirccussal', 'designation']),
            models.Index(fields=['sirccussal', 'statut']),
        ]

    def __str__(self):
        return f"{self.designation or self.get_statut_display() or 'Sans libellé'} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"

class ServiceSoin(TimespantedModel):
    """Référentiel des types / services de soins du centre médical.

    Répond à : « Pour quel type de prise en charge ou de service le patient
    s'est-il présenté ? » (Consultation générale, Consultation spécialisée,
    Traitement, Soins infirmiers, …). Extensible via l'admin / seed, sans
    modifier le code métier.
    """
    code = models.CharField(max_length=50, blank=True, null=True, verbose_name="Code")
    designation = models.CharField(max_length=150, blank=True, null=True, verbose_name="Désignation")
    description = models.TextField(blank=True, null=True, verbose_name="Description")
    ordre = models.PositiveIntegerField(default=0, verbose_name="Ordre")
    actif = models.BooleanField(default=True, verbose_name="Actif")
    facturable = models.BooleanField(
        default=True, verbose_name="Service facturable",
        help_text="Décoché, ce service ne crée aucune ligne de facturation ; "
                  "si une orientation est prévue, le patient passe directement au service suivant.")

    orientations = models.ManyToManyField('parametrage.Flocation', blank=True,
                                          verbose_name="Orientations possibles",
                                          help_text="Affectations (MEDECIN, INFIRMIER…) vers lesquelles un patient de ce service peut être orienté. Gérable dans l'admin.",
                                          related_name='services_orientations')

    class Meta:
        verbose_name = "Service de soins"
        verbose_name_plural = "Services de soins"
        ordering = ['ordre', 'designation']
        indexes = [
            models.Index(fields=['sirccussal', 'designation']),
        ]

    def __str__(self):
        return f"{self.designation or self.code or 'Service de soins'} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"

    @property
    def categories_professionnelles(self):
        """Catégories de professionnels autorisées pour ce service.

        S'appuie d'abord sur les orientations réellement configurées dans
        l'administration (MEDECIN / INFIRMIER), puis sur la nature du service
        lorsque la relation n'est pas renseignée. Un service de soins/prisse en
        charge infirmière n'accepte pas un médecin ; une consultation médicale
        n'accepte pas un infirmier.
        """
        locs = {o.location.upper() for o in self.orientations.all()
                if getattr(o, 'location', None)}
        cats = set()
        if 'MEDECIN' in locs:
            cats.add('MEDECIN')
        if 'INFIRMIER' in locs:
            cats.add('INFIRMIER')
        if cats:
            return cats
        texte = ((self.code or '') + ' ' + (self.designation or '')).upper()
        if any(x in texte for x in ('PRISE_EN_CHARGE', 'SOIN', 'INFIRM', 'TRAITEMENT', 'PANSEMENT')):
            return {'INFIRMIER'}
        if any(x in texte for x in ('CONSULT', 'MEDECINE', 'MÉDECINE', 'APTITUDE',
                                    'URGENCE', 'IMAGERIE', 'LABORATOIRE', 'PHARMACIE')):
            return {'MEDECIN'}
        return {'MEDECIN'}

    def accepte_medecin(self):
        return 'MEDECIN' in self.categories_professionnelles

    def accepte_infirmier(self):
        return 'INFIRMIER' in self.categories_professionnelles

class EtapeConsultation(TimespantedModel):
    """Référentiel paramétrable des étapes d'une consultation (géré par l'admin)."""
    designation = models.CharField(max_length=150, blank=True, null=True, verbose_name="Désignation")
    description = models.TextField(blank=True, null=True, verbose_name="Description")
    ordre = models.PositiveIntegerField(default=0, verbose_name="Ordre")
    obligatoire = models.BooleanField(default=True, verbose_name="Obligatoire")
    actif = models.BooleanField(default=True, verbose_name="Actif")
    # REGROUPEMENT DU BILAN CLINIQUE (demande utilisateur).
    #
    # Les étapes cochées ici sont rendues ENSEMBLE, en sections défilantes,
    # au lieu d'être parcourues une par une. Le regroupement n'est plus déduit
    # d'un libellé : il est paramétré PAR SUCCURSALE (la fiche porte déjà
    # `sirccussal`, donc sa société), depuis l'admin. La migration initiale
    # coche les sept premières étapes par `ordre` ; l'administrateur ajuste
    # ensuite librement.
    regroupee = models.BooleanField(
        default=False,
        verbose_name="Regrouper dans le bilan clinique",
        help_text="Les étapes cochées s'affichent ensemble dans une seule "
                  "interface défilante.")
    auto_terminee = models.BooleanField(
        default=False,
        verbose_name="Terminée automatiquement à la création",
        help_text="Ex. : prise des signes vitaux déjà faite avant le médecin.")
    diagnostique = models.BooleanField(
        default=False,
        verbose_name="Étape diagnostic / décision",
        help_text="Étape finale qui enregistre le Diagnostique (table conservée) et termine la consultation.")
    # Indicateur SÉPARÉ de `diagnostique`, et c'est tout l'intérêt : jusqu'ici un
    # seul booléen disait à la fois « cette étape clôt » et « cette étape écrit
    # le diagnostic », si bien qu'on ne pouvait pas nourrir le diagnostic depuis
    # une étape intermédiaire sans la transformer en étape finale.
    # Les quatre combinaisons sont désormais possibles.
    alimente_diagnostic = models.BooleanField(
        default=False,
        verbose_name="Alimente le diagnostic",
        help_text="Les données saisies dans cette étape sont aussi reportées dans le "
                  "Diagnostic de la consultation (observation et décision). La donnée "
                  "reste dans l'étape : elle vit aux deux endroits, par conception. "
                  "Indépendant de « étape diagnostic » : une étape intermédiaire peut "
                  "nourrir le diagnostic sans terminer la consultation.")
    # Troisième déclencheur, indépendant des deux autres, comme `alimente_diagnostic`
    # l'est de `diagnostique`. Jusqu'ici la prescription n'était proposée qu'APRÈS
    # la clôture (bouton dans la zone de retour) : le médecin prescrivait donc
    # toujours en fin de parcours. Une étape peut désormais la demander, et les
    # trois responsabilités — alimenter le diagnostic, prescrire, être l'étape
    # finale — se combinent librement.
    exige_prescription = models.BooleanField(
        default=False,
        verbose_name="Nécessite une prescription",
        help_text="Affiche « Proposer un traitement » dans cette étape. La prescription "
                  "est rattachée à la consultation en cours, sans la clôturer, et peut "
                  "être enregistrée même si d'autres étapes restent à remplir.")
    paraclinique = models.BooleanField(
        default=False,
        verbose_name="Étape des examens paracliniques",
        help_text="Étape où le médecin prescrit ses examens de laboratoire et d'imagerie. "
                  "Marquée par un booléen, comme l'étape diagnostic : renommer l'étape ne "
                  "casse donc rien.")
    # SEPTIÈME booléen du référentiel, et il est posé ICI, à côté de
    # `paraclinique`, parce que les deux forment une PAIRE : l'un dit où l'on
    # DEMANDE les examens, l'autre où l'on en LIT les résultats.
    #
    # POURQUOI UN CHAMP DE PLUS, plutôt que réutiliser `paraclinique`. Les deux
    # rôles se ressemblent et ne se confondent pas : prescrire est un geste du
    # MÉDECIN, lire un résultat est une ATTENTE — le résultat n'arrive qu'après
    # le passage du laboratoire, souvent à une autre venue, parfois sur une
    # étape que le praticien n'ouvre qu'une fois les examens revenus. Les lier
    # obligerait à prescrire et à conclure sur le même écran, ce qui est
    # exactement ce que la tâche 31 avait écarté en séparant `diagnostique` de
    # `alimente_diagnostic`. Le précédent est déjà dans ce modèle : on ajoute un
    # booléen indépendant, la migration n'écrit rien, et les deux se combinent
    # librement (une étape peut même porter les deux).
    #
    # `default=False` : au déploiement, AUCUNE étape existante ne devient
    # « résultats ». Le référentiel reste tel quel, et c'est à l'admin de
    # marquer l'étape — comme pour `paraclinique`, dont la migration n'a marqué
    # que « Examen clinique », et seulement si ce nom existait.
    resultats_paracliniques = models.BooleanField(
        default=False,
        verbose_name="Étape des résultats d'examens paracliniques",
        help_text="Étape où le médecin LIT les résultats de laboratoire et d'imagerie "
                  "de la consultation, quel que soit l'endroit d'où les examens ont été "
                  "demandés. Indépendant de « étape des examens paracliniques » : une "
                  "étape peut prescrire, lire, ou faire les deux.")
    # Étape RÉCURRENTE : « Suivi et contrôle », par exemple. Une consultation reste
    # ouverte tant que le médecin ne l'a pas clôturée ; un patient peut donc
    # revenir plusieurs fois pour un suivi, et chaque venue doit produire SON
    # enregistrement — sans écraser le précédent.
    #
    # Cinquième booléen du référentiel, indépendant des quatre autres (comme
    # `alimente_diagnostic` l'est de `diagnostique`) : une étape récurrente peut
    # aussi alimenter le diagnostic et exiger une prescription.
    #
    # Les étapes NON récurrentes gardent leur comportement : une étape déjà
    # remplie reste modifiable, elle ne se duplique jamais.
    recurrente = models.BooleanField(
        default=False,
        verbose_name="Étape récurrente (suivi)",
        help_text="Cette étape peut être enregistrée PLUSIEURS FOIS dans la même "
                  "consultation : chaque nouveau passage produit un nouvel "
                  "enregistrement (un suivi), et les précédents sont conservés. "
                  "Les autres étapes restent uniques et modifiables.")
    # SIXIÈME booléen du référentiel, indépendant des cinq autres — même
    # raisonnement que `alimente_diagnostic` face à `diagnostique`.
    #
    # Une étape de suivi clinique se lit S-O-A-P-T : Subjectif, Objectif,
    # Analyse, Plan, Traitement. Jusqu'ici le médecin écrivait tout cela dans le
    # champ « résultat », un texte libre unique — impossible de relire seulement
    # l'Objectif d'un suivi à l'autre, ni de comparer deux venues.
    #
    # Ce booléen ne fait que DONNER LES CINQ CHAMPS à l'étape : il ne code aucune
    # structure en dur. Les cinq champs sont des lignes du référentiel
    # `EtapeChamp` (codes STABLES `SUBJECTIF`…`TRAITEMENT`), donc renommables et
    # rechargeables depuis l'admin, et chaque exécution garde les SIENNES
    # (`ConsultationEtapeValeur` est rattachée à l'exécution, pas à l'étape).
    #
    # Séparé de `recurrente` à dessein : une étape récurrente n'est pas
    # forcément un suivi clinique (une étape « Antécédents » se répète sans
    # pour autant se lire en S/O/A/P/T), et un suivi S/O/A/P/T peut n'être
    # enregistré qu'une fois. Les deux propriétés se combinent librement.
    soapt = models.BooleanField(
        default=False,
        verbose_name="Structure S-O-A-P-T (suivi clinique)",
        help_text="Donne à cette étape les cinq champs Subjectif, Objectif, "
                  "Analyse, Plan et Traitement, affichés séparément.")

    class Meta:
        verbose_name = "Étape de consultation"
        verbose_name_plural = "Étapes de consultation"
        ordering = ['ordre', 'id']
        indexes = [
            models.Index(fields=['sirccussal', 'actif', 'ordre']),
        ]

    def __str__(self):
        return f"{self.designation or 'Étape'} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"

class ConsultationEtape(TimespantedModel):
    """Exécution d'une étape pour une consultation donnée (snapshot du workflow).

    Une étape RÉCURRENTE (`EtapeConsultation.recurrente`) a plusieurs exécutions
    dans la même consultation : une par venue, chacune conservée. Les étapes
    normales n'en ont qu'une, qui se corrige en place.
    """
    consultation = models.ForeignKey(Consultation, on_delete=models.CASCADE,
                                     null=True, blank=True, verbose_name="Consultation")
    # VENUE pendant laquelle l'étape a été faite. Sans elle, deux suivis de la
    # même étape seraient indistinguables dans la chronologie : on saurait quoi a
    # été fait, jamais à quelle occasion. Nullable — les exécutions antérieures
    # restent au niveau de l'épisode, et l'écran le dit plutôt que d'inventer.
    passage = models.ForeignKey('Passage', on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='etapes', verbose_name="Passage (venue)")
    etape = models.ForeignKey(EtapeConsultation, on_delete=models.SET_NULL,
                              null=True, blank=True, verbose_name="Étape")
    ordre = models.PositiveIntegerField(default=0, verbose_name="Ordre")
    statut = models.CharField(max_length=12, choices=statut_etape,
                              default='EN_ATTENTE', verbose_name="Statut")
    resultat = models.TextField(blank=True, null=True, verbose_name="Données de l'étape")
    date_debut = models.DateTimeField(blank=True, null=True, verbose_name="Début")
    date_fin = models.DateTimeField(blank=True, null=True, verbose_name="Fin")

    class Meta:
        verbose_name = "Étape de consultation (exécution)"
        verbose_name_plural = "Étapes de consultation (exécutions)"
        ordering = ['ordre', 'id']
        indexes = [
            models.Index(fields=['consultation', 'ordre']),
            models.Index(fields=['consultation', 'statut']),
        ]

    def __str__(self):
        return (f"{self.etape.designation if self.etape else 'Étape'} / "
                f"Consultation {self.consultation_id or '-'} - {self.get_statut_display()}")


# ---------------------------------------------------------------------------
# RENDEZ-VOUS MÉDICAUX
#
# Le rendez-vous n'est PAS une consultation : il garde le lien vers la
# consultation d'origine (ou seulement vers un patient, ou rien du tout), et
# c'est la réception/triage qui décide, au moment de la venue, de créer ou de
# reprendre un passage. Aucune consultation artificielle n'est créée ici.
#
# STATUTS : le projet n'avait aucun workflow de rendez-vous ; ces quatre états
# décrivent ce qui est réellement observable. « Annulé » est le seul état
# exclu du quota : un rendez-vous annulé ne consomme pas de place.
# ---------------------------------------------------------------------------

STATUTS_RENDEZ_VOUS = (
    ('PLANIFIE', 'Planifié'),
    ('HONORE', 'Honoré'),
    ('ANNULE', 'Annulé'),
    ('NON_HONORE', 'Non honoré'),
)
STATUTS_RENDEZ_VOUS_ACTIFS = ('PLANIFIE', 'HONORE', 'NON_HONORE')


class RendezVous(TimespantedModel):
    """Un rendez-vous programmé par un médecin ou un agent autorisé.

    `patient` et `consultation` sont FACULTATIFS : les trois combinaisons
    demandées par le cahier des charges sont possibles. `date_rdv` reste la
    seule information obligatoire. `sirccussal`, `user` et les horodatages
    viennent de `TimespantedModel` — même traçabilité que le reste du projet.
    """

    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL,
                                null=True, blank=True,
                                related_name='rendez_vous',
                                verbose_name="Patient")
    consultation = models.ForeignKey(Consultation, on_delete=models.SET_NULL,
                                     null=True, blank=True,
                                     related_name='rendez_vous',
                                     verbose_name="Consultation d'origine")
    motif = models.TextField(blank=True, null=True, verbose_name="Motif")
    date_rdv = models.DateField(verbose_name="Date du rendez-vous")
    heure_rdv = models.TimeField(null=True, blank=True,
                                 verbose_name="Heure du rendez-vous")
    medecin = models.ForeignKey(Medecin, on_delete=models.SET_NULL,
                                null=True, blank=True,
                                related_name='rendez_vous',
                                verbose_name="Médecin ayant donné le rendez-vous")
    # ÉTAPE DU PARCOURS : FK quand elle existe encore, et LIBELLÉ figé pour que
    # l'information reste lisible même si le référentiel change ou si
    # l'exécution est supprimée. Les deux champs sont volontairement séparés :
    # le premier sert aux liens, le second à l'affichage historique.
    etape = models.ForeignKey(ConsultationEtape, on_delete=models.SET_NULL,
                              null=True, blank=True,
                              related_name='rendez_vous',
                              verbose_name="Étape de la consultation")
    etape_libelle = models.CharField(max_length=150, blank=True, null=True,
                                     verbose_name="Libellé de l'étape")
    statut = models.CharField(max_length=12, choices=STATUTS_RENDEZ_VOUS,
                              default='PLANIFIE', verbose_name="Statut")
    motif_annulation = models.CharField(max_length=250, blank=True, null=True,
                                        verbose_name="Motif d'annulation")
    # TRAÇABILITÉ : `user` (hérité) reste le CRÉATEUR. Ces deux liens
    # enregistrent le responsable d'une modification et d'une annulation, sans
    # écraser l'origine du rendez-vous.
    modifie_par = models.ForeignKey('parametrage.CustomUser',
                                    on_delete=models.SET_NULL, null=True,
                                    blank=True, related_name='rendez_vous_modifies',
                                    verbose_name="Modifié par")
    annule_par = models.ForeignKey('parametrage.CustomUser',
                                   on_delete=models.SET_NULL, null=True,
                                   blank=True, related_name='rendez_vous_annules',
                                   verbose_name="Annulé par")
    date_annulation = models.DateTimeField(null=True, blank=True,
                                           verbose_name="Date d'annulation")

    class Meta:
        verbose_name = "Rendez-vous"
        verbose_name_plural = "Rendez-vous"
        ordering = ['date_rdv', 'heure_rdv', 'id']
        indexes = [
            models.Index(fields=['sirccussal', 'date_rdv']),
            models.Index(fields=['medecin', 'date_rdv']),
            models.Index(fields=['statut', 'date_rdv']),
            models.Index(fields=['patient', 'date_rdv']),
        ]

    def __str__(self):
        patient = self.patient.nom if self.patient else 'Sans patient'
        return f"RDV {self.date_rdv} - {patient}"

    @property
    def est_actif(self):
        """Un rendez-vous annulé ne consomme pas de place dans le quota."""
        return self.statut in STATUTS_RENDEZ_VOUS_ACTIFS

    def clean(self):
        """Cohérence patient / consultation, contrôlée AUSSI côté modèle.

        La vue vérifie déjà cette règle ; elle est répétée ici pour que
        l'administration Django et tout futur point d'écriture ne puissent pas
        enregistrer une consultation rattachée à un autre patient.
        """
        from django.core.exceptions import ValidationError
        if self.consultation_id and self.patient_id:
            patient_consultation = self.consultation.patient_id
            if patient_consultation and patient_consultation != self.patient_id:
                raise ValidationError(
                    "Le patient sélectionné ne correspond pas à celui de la "
                    "consultation.")


# ---------------------------------------------------------------------------
# CHAMPS SAISISSABLES D'UNE ÉTAPE
#
# Une étape ne portait jusqu'ici qu'un unique champ « résultat », un texte
# libre : impossible de demander au médecin de cocher des antécédents, de
# choisir dans une liste, ou de saisir une valeur propre à l'étape.
#
# La structure est RELATIONNELLE, en trois niveaux — c'est ce que demande le
# cloisonnement métier : on ne stocke jamais « Diabète, Hypertension, Asthme »
# dans une chaîne, sinon on ne peut ni compter, ni filtrer, ni renommer une
# option sans réécrire tout l'historique.
#
#     EtapeChamp           « quels champs porte cette étape ? »
#       └── EtapeChampOption   « quelles cases peut-on cocher ? »
#
#     ConsultationEtapeValeur  « qu'a-t-on coché, pour CETTE exécution ? »
#
# La valeur est rattachée à l'EXÉCUTION (`ConsultationEtape`) et non à la
# consultation : une étape récurrente produit un enregistrement par venue, et
# chaque suivi garde donc SES antécédents. L'historique n'est jamais écrasé —
# il est déjà préservé par le mécanisme des suivis.
# ---------------------------------------------------------------------------

TYPES_CHAMP_ETAPE = (
    ('TEXTE', 'Texte court'),
    ('TEXTE_LONG', 'Texte long'),
    ('NOMBRE', 'Nombre'),
    ('MULTI_CHECKBOX', 'Choix multiples (cases à cocher)'),
)


class EtapeChamp(TimespantedModel):
    """Un champ SAISISSABLE dans une étape de consultation.

    Défini au référentiel (`EtapeConsultation`), donc commun à toutes les
    consultations qui suivent cette étape — et cloisonné par société comme le
    reste du référentiel, puisque `EtapeChamp.etape.sirccussal` porte déjà le
    périmètre.

    `code` est l'identifiant STABLE du champ, celui qu'utilisent l'enregistrement
    et les relectures. Le libellé, lui, est purement affiché : le renommer ne
    casse rien.
    """
    etape = models.ForeignKey(EtapeConsultation, on_delete=models.CASCADE,
                              related_name='champs', verbose_name="Étape")
    code = models.CharField(max_length=50, verbose_name="Code",
                            help_text="Identifiant stable du champ (ex. antecedents). "
                                      "Ne pas modifier une fois utilisé.")
    libelle = models.CharField(max_length=150, verbose_name="Libellé")
    type = models.CharField(max_length=20, choices=TYPES_CHAMP_ETAPE, default='TEXTE',
                            verbose_name="Type de champ")
    aide = models.CharField(max_length=250, blank=True, null=True,
                            verbose_name="Texte d'aide",
                            help_text="Affiché sous le libellé, pour guider la saisie.")
    ordre = models.PositiveIntegerField(default=0, verbose_name="Ordre")
    obligatoire = models.BooleanField(default=False, verbose_name="Obligatoire")
    actif = models.BooleanField(default=True, verbose_name="Actif")

    class Meta:
        verbose_name = "Champ d'étape"
        verbose_name_plural = "Champs d'étape"
        ordering = ['ordre', 'id']
        # Un même code ne peut pas désigner deux champs de la même étape : sinon
        # l'enregistrement d'une valeur deviendrait ambigu.
        unique_together = [('etape', 'code')]
        indexes = [
            models.Index(fields=['etape', 'actif', 'ordre']),
        ]

    def __str__(self):
        return f"{self.libelle} ({self.get_type_display()})"


class EtapeChampOption(TimespantedModel):
    """Une OPTION cochable d'un champ (une ligne de cases à cocher).

    Créer une option ne demande aucune modification du code : c'est un
    référentiel, administré comme celui des motifs de passage. Chaque société
    peut donc avoir ses propres antécédents.
    """
    champ = models.ForeignKey(EtapeChamp, on_delete=models.CASCADE,
                              related_name='options', verbose_name="Champ")
    libelle = models.CharField(max_length=150, verbose_name="Libellé")
    ordre = models.PositiveIntegerField(default=0, verbose_name="Ordre")
    actif = models.BooleanField(default=True, verbose_name="Actif")

    class Meta:
        verbose_name = "Option de champ"
        verbose_name_plural = "Options de champ"
        ordering = ['ordre', 'id']
        indexes = [
            models.Index(fields=['champ', 'actif', 'ordre']),
        ]

    def __str__(self):
        return self.libelle


class ConsultationEtapeValeur(TimespantedModel):
    """Valeur saisie pour UN champ, sur UNE exécution d'étape.

    Deux formes, selon le type du champ :

      * `MULTI_CHECKBOX` : UNE LIGNE PAR OPTION COCHÉE (`option` renseignée) ;
      * les autres types  : UNE SEULE ligne portant `valeur`.

    C'est ce découpage qui permet de compter (« combien de patients
    diabétiques ? »), de filtrer, et de renommer une option sans toucher aux
    enregistrements — ce qu'une chaîne « Diabète, Hypertension » interdit.

    Rattachée à l'EXÉCUTION et non à la consultation : un nouveau suivi crée un
    nouvel enregistrement, donc de nouvelles valeurs, et celles du suivi
    précédent restent intactes.
    """
    consultation_etape = models.ForeignKey(ConsultationEtape, on_delete=models.CASCADE,
                                           related_name='valeurs',
                                           verbose_name="Exécution d'étape")
    champ = models.ForeignKey(EtapeChamp, on_delete=models.CASCADE,
                              related_name='valeurs', verbose_name="Champ")
    # Renseignée pour MULTI_CHECKBOX — une ligne par case cochée.
    option = models.ForeignKey(EtapeChampOption, on_delete=models.CASCADE,
                               null=True, blank=True, related_name='valeurs',
                               verbose_name="Option cochée")
    # Renseignée pour les types libres (texte, nombre). Même colonne pour tous :
    # un champ ne change pas de type en cours de route.
    valeur = models.TextField(blank=True, null=True, verbose_name="Valeur saisie")

    class Meta:
        verbose_name = "Valeur de champ d'étape"
        verbose_name_plural = "Valeurs de champs d'étape"
        ordering = ['champ__ordre', 'option__ordre', 'id']
        # Deux fois la même case cochée sur la même exécution n'a pas de sens.
        # Les lignes à `option` NULL (champs libres) ne sont pas contraintes :
        # PostgreSQL considère deux NULL comme distincts, c'est l'enregistrement
        # qui garantit l'unicité pour les types libres.
        unique_together = [('consultation_etape', 'champ', 'option')]
        indexes = [
            models.Index(fields=['consultation_etape', 'champ']),
            models.Index(fields=['champ', 'option']),
        ]

    def __str__(self):
        return (f"{self.champ.libelle if self.champ else 'Champ'} = "
                f"{self.option.libelle if self.option else (self.valeur or '')}")


class AntecedentPatient(TimespantedModel):
    """Un ANTÉCÉDENT DU PATIENT — une ligne du dossier médical longitudinal.

    LE PROBLÈME QUE CE MODÈLE RÉSOUT. L'étape « Antécédents » ne savait dire que
    « ces cases étaient cochées pendant CETTE consultation » : `ConsultationEtapeValeur`
    est rattachée à une EXÉCUTION, pas au patient. Le dossier ne conservait donc
    ni date de l'événement, ni précision, ni plusieurs occurrences d'un même
    antécédent (trois paludismes à trois dates différentes), et il fallait
    reconstituer l'historique en relisant toutes les consultations.

    ICI, LA LIGNE APPARTIENT AU PATIENT. Elle ne remplace PAS le référentiel :
    `option` pointe toujours sur la même `EtapeChampOption` que la case cochée,
    et le champ « Antécédents » garde sa sélection par consultation. On ajoute
    une couche longitudinale, on ne crée pas un second catalogue.

    SNAPSHOT DE LIBELLÉ (`libelle`, `categorie`). Un antécédent enregistré doit
    rester lisible même si l'option est renommée ou supprimée du référentiel :
    une information médicale déjà saisie ne peut pas dépendre d'une ligne
    d'administration. Les deux colonnes figent ce qui était affiché au moment de
    l'enregistrement ; `option`/`champ` restent les liens vers le référentiel
    (SET_NULL : leur suppression ne détruit jamais l'historique).

    SUPPRESSION LOGIQUE (`supprime`). Une information médicale ne s'efface pas
    silencieusement : l'écran retire la ligne de la liste, mais la ligne reste en
    base avec qui l'a retirée et quand. Elle peut être restaurée. C'est ce que
    demande la traçabilité médicale, et c'est préférable à un DELETE physique.

    ORIGINE (`consultation`, `passage`, `consultation_etape`). Le dossier est
    UNIQUE et partagé entre consultations classiques et médecine du travail : ces
    liens disent D'OÙ vient l'enregistrement sans jamais restreindre sa
    visibilité aux seules consultations qui l'ont créé.
    """

    patient = models.ForeignKey(
        Patient, on_delete=models.CASCADE,
        related_name='antecedents_medicaux', verbose_name="Patient")
    # Référentiel d'origine — nullable pour survivre à une suppression d'option.
    option = models.ForeignKey(
        EtapeChampOption, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='antecedents_patient', verbose_name="Option du référentiel")
    champ = models.ForeignKey(
        EtapeChamp, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='antecedents_patient', verbose_name="Champ d'origine")
    # SNAPSHOT : le libellé tel qu'il était affiché, pour que l'historique reste
    # lisible même après un renommage ou une suppression du référentiel.
    libelle = models.CharField(max_length=150, verbose_name="Antécédent")
    categorie = models.CharField(max_length=150, blank=True, null=True,
                                 verbose_name="Catégorie")
    # Date de L'ÉVÉNEMENT (et non date de saisie) : « Paludisme — janvier 2024 ».
    # Nullable : un antécédent ancien peut ne pas avoir de date connue, et on
    # n'invente jamais une date.
    date_antecedent = models.DateField(blank=True, null=True,
                                       verbose_name="Date de l'antécédent")
    description = models.TextField(blank=True, null=True,
                                   verbose_name="Informations complémentaires")
    # TRAÇABILITÉ DE L'ORIGINE, sans cloisonner la visibilité.
    consultation = models.ForeignKey(
        Consultation, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='antecedents_patient', verbose_name="Consultation d'origine")
    passage = models.ForeignKey(
        Passage, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='antecedents_patient', verbose_name="Venue d'origine")
    # L'exécution d'étape qui a créé la ligne : elle rend l'enregistrement
    # IDEMPOTENT (revalider une étape ne duplique pas l'antécédent), sans faire
    # de l'exécution la propriétaire de l'historique.
    consultation_etape = models.ForeignKey(
        ConsultationEtape, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='antecedents_patient', verbose_name="Étape d'origine")

    # --- Suppression LOGIQUE (traçabilité médicale) ------------------------
    supprime = models.BooleanField(default=False, verbose_name="Supprimé")
    supprime_le = models.DateTimeField(null=True, blank=True,
                                      verbose_name="Supprimé le")
    supprime_par = models.ForeignKey(
        CustomUser, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='antecedents_supprimes', verbose_name="Supprimé par")

    class Meta:
        verbose_name = "Antécédent du patient"
        verbose_name_plural = "Antécédents du patient"
        # Tri de repli : la chronologie exacte est recalculée dans la vue, où
        # les lignes sans date connue passent après celles qui en ont une.
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['patient', 'supprime', 'date_antecedent']),
            models.Index(fields=['sirccussal', 'patient']),
            models.Index(fields=['option']),
        ]

    def __str__(self):
        date = (self.date_antecedent.strftime('%d/%m/%Y')
                if self.date_antecedent else 'sans date')
        return f"{self.libelle} — {date} — {self.patient.nom if self.patient else 'N/A'}"


STATUTS_CONSOMMATION = (
    ('EN_ATTENTE', 'En attente de validation'),
    ('VALIDEE', 'Sortie validée'),
    ('REFUSEE', 'Refusée'),
    ('ANNULEE', 'Annulée'),
)

STATUTS_TRANSFERT_PRODUIT = (
    ('DEMANDE', 'Demandé'),
    ('TRANSFERE', 'Transféré au service'),
    ('REFUSE', 'Refusé'),
    ('ANNULE', 'Annulé'),
)


class TransfertProduitService(TimespantedModel):
    """TRANSFERT d'un produit de la pharmacie vers un service bénéficiaire.

    DISTINCTION FONDAMENTALE (tâche 157) :

      * la validation de CE transfert ne déduit PAS le stock principal ; elle
        rend la quantité disponible dans le service ;
      * les consommations du service sont des `ConsommationAccessoire`
        rattachées à ce transfert ; leur validation par la pharmacie crée LA
        sortie de stock, une seule fois.

    `quantite_restante` est donc toujours calculée à partir des consommations
    non annulées et non refusées : les deux interfaces lisent la même valeur.
    """
    reference = models.CharField(max_length=30, blank=True, null=True,
                                 verbose_name="Référence du transfert")
    article = models.ForeignKey(
        Farticle, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='transferts_service', verbose_name="Produit")
    emballage = models.ForeignKey(
        Femballage, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Conditionnement")
    service = models.ForeignKey(
        Flocation, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='transferts_produits', verbose_name="Service bénéficiaire")
    quantite_demandee = models.FloatField(default=0,
                                          verbose_name="Quantité demandée")
    quantite_transferee = models.FloatField(default=0,
                                            verbose_name="Quantité transférée")
    # PRIX HISTORIQUE DU TRANSFERT (tâche 158) : capturé AU MOMENT de la
    # validation par la pharmacie, pour valoriser le rapport sans recalculer
    # une ancienne opération avec le prix actuel. NULL sur les transferts
    # antérieurs : le rapport le signale et retombe sur le prix courant.
    prix_unitaire = models.FloatField(null=True, blank=True,
                                      verbose_name="Prix unitaire au transfert")
    devise = models.CharField(max_length=3, blank=True, null=True,
                              verbose_name="Devise du prix")
    statut = models.CharField(max_length=12, choices=STATUTS_TRANSFERT_PRODUIT,
                              default='DEMANDE', verbose_name="Statut")
    motif = models.CharField(max_length=250, blank=True, null=True,
                             verbose_name="Motif / observation")
    motif_refus = models.CharField(max_length=250, blank=True, null=True,
                                   verbose_name="Motif du refus")
    demande_par = models.ForeignKey(
        CustomUser, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Demandé par")
    date_demande = models.DateTimeField(default=timezone.now,
                                        verbose_name="Demandé le")
    transfere_par = models.ForeignKey(
        CustomUser, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Transféré par")
    date_transfert = models.DateTimeField(null=True, blank=True,
                                          verbose_name="Transféré le")

    class Meta:
        verbose_name = "Transfert de produit au service"
        verbose_name_plural = "Transferts de produits aux services"
        ordering = ['-date_demande', '-id']
        indexes = [
            models.Index(fields=['sirccussal', 'service', 'statut']),
            models.Index(fields=['article', 'date_demande']),
            models.Index(fields=['statut', 'date_demande']),
        ]

    def save(self, *args, **kwargs):
        if self.motif:
            self.motif = self.motif.upper()
        if self.motif_refus:
            self.motif_refus = self.motif_refus.upper()
        super().save(*args, **kwargs)

    def _consommations_actives(self):
        """Consommations qui comptent encore dans le restant du service."""
        return [c for c in self.consommations.all()
                if not c.annulee and c.statut != 'REFUSEE']

    @property
    def quantite_consommee(self):
        return sum(float(c.quantite or 0) for c in self._consommations_actives())

    @property
    def quantite_consommee_en_attente(self):
        return sum(float(c.quantite or 0)
                   for c in self._consommations_actives()
                   if c.statut == 'EN_ATTENTE')

    @property
    def quantite_consommee_validee(self):
        return sum(float(c.quantite or 0)
                   for c in self._consommations_actives()
                   if c.statut == 'VALIDEE')

    @property
    def quantite_restante(self):
        return max(0.0, float(self.quantite_transferee or 0)
                   - self.quantite_consommee)

    def __str__(self):
        return '%s × %s — %s' % (
            self.article.designation if self.article else 'Produit',
            self.quantite_transferee or self.quantite_demandee,
            self.service.designation if self.service else 'Service')


class ConsommationAccessoire(TimespantedModel):
    """UTILISATION DIRECTE d'un produit pharmaceutique par la Prise en charge.

    C'est un acte DIFFÉRENT d'une prescription, d'une délivrance ou d'une
    vente : l'agent consomme un cathéter, une seringue, un flacon… pour un
    patient. Le stock est déduit UNE fois, par le mouvement `Fmvts` de sortie
    référencé ici (`mouvement`).

    L'HISTORIQUE N'EST JAMAIS SUPPRIMÉ : une annulation est logique
    (`annulee`), et une correction de quantité laisse une ligne
    `ModificationConsommation` (avant/après, utilisateur, date, motif).
    """
    # RÉFÉRENCE COMMUNE aux lignes d'UNE MÊME consommation (plusieurs produits).
    reference = models.CharField(max_length=30, blank=True, null=True,
                                 verbose_name="Référence de la consommation")
    article = models.ForeignKey(
        Farticle, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='consommations_accessoires', verbose_name="Produit")
    emballage = models.ForeignKey(
        Femballage, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Conditionnement")
    # TRANSFERT D'ORIGINE (tâche 157) : la consommation d'un produit reçu dans
    # un service est rattachée au transfert qui l'a rendu disponible. NULL pour
    # les anciennes consommations d'accessoires, qui n'avaient pas de transfert.
    transfert = models.ForeignKey(
        TransfertProduitService, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='consommations', verbose_name="Transfert au service")
    # QUANTITÉ DÉCLARÉE par la Prise en charge. Elle ne déduit RIEN du stock :
    # seule la validation par la pharmacie crée le mouvement physique.
    quantite = models.FloatField(default=0, verbose_name="Quantité déclarée")
    # QUANTITÉ SORTIE, fixée à la validation par la pharmacie. Nullable : une
    # consommation en attente n'a pas encore de sortie.
    quantite_sortie = models.FloatField(null=True, blank=True,
                                        verbose_name="Quantité sortie")
    patient = models.ForeignKey(
        Patient, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='consommations_accessoires', verbose_name="Patient")
    passage = models.ForeignKey(
        'Passage', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='consommations_accessoires', verbose_name="Passage")
    consultation = models.ForeignKey(
        'Consultation', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='consommations_accessoires', verbose_name="Consultation")
    # MÉDECIN PRESCRIPTEUR de la consommation. Relation vers la fiche
    # praticien : le nom n'est jamais recopié en texte libre. Il peut être
    # déduit de la consultation quand celle-ci en porte un, ou choisi
    # directement dans le formulaire de la Prise en charge.
    medecin_prescripteur = models.ForeignKey(
        'Medecin', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='consommations_accessoires',
        verbose_name="Médecin prescripteur")
    date = models.DateTimeField(default=timezone.now, verbose_name="Date et heure")
    motif = models.CharField(max_length=250, blank=True, null=True,
                             verbose_name="Motif / observation")
    # Mouvement de sortie qui a déduit le stock. SET_NULL : une purge de
    # mouvements ne doit pas effacer la trace de la consommation.
    mouvement = models.ForeignKey(
        Fmvts, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='consommations_accessoires', verbose_name="Mouvement de stock")

    # ÉTAT DE VALIDATION (tâche 146) : la déclaration et la sortie physique
    # sont DEUX opérations distinctes, et une consommation validée ne peut
    # jamais produire une seconde sortie.
    facturable = models.BooleanField(
        default=True, verbose_name="Consommation facturable",
        help_text="Décoché : consommation interne du service, sans ligne à payer pour le patient.")
    statut = models.CharField(max_length=12, choices=STATUTS_CONSOMMATION,
                              default='EN_ATTENTE', verbose_name="Statut")
    validee_par = models.ForeignKey(
        CustomUser, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Sortie validée par")
    date_validation = models.DateTimeField(null=True, blank=True,
                                           verbose_name="Validée le")
    motif_refus = models.CharField(max_length=250, blank=True, null=True,
                                   verbose_name="Motif du refus")

    annulee = models.BooleanField(default=False, verbose_name="Annulée")
    date_annulation = models.DateTimeField(null=True, blank=True,
                                           verbose_name="Annulée le")
    annulee_par = models.ForeignKey(
        CustomUser, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Annulée par")
    motif_annulation = models.CharField(max_length=250, blank=True, null=True,
                                        verbose_name="Motif de l'annulation")

    class Meta:
        verbose_name = "Consommation d'accessoire"
        verbose_name_plural = "Consommations d'accessoires"
        ordering = ['-date', '-id']
        indexes = [
            models.Index(fields=['sirccussal', 'date']),
            models.Index(fields=['patient', 'date']),
            models.Index(fields=['article', 'date']),
            models.Index(fields=['statut', 'date']),
        ]

    def save(self, *args, **kwargs):
        # EXIGENCE DE MISE EN FORME : un libellé/description saisi est
        # enregistré en MAJUSCULES, côté backend, quel que soit l'écran.
        if self.motif:
            self.motif = self.motif.upper()
        if self.motif_annulation:
            self.motif_annulation = self.motif_annulation.upper()
        if self.motif_refus:
            self.motif_refus = self.motif_refus.upper()
        super().save(*args, **kwargs)

    @property
    def patient_ou_consultation_local(self):
        """Libellé de destination : patient, consultation ou local/succursale.

        Ne jamais retourner une colonne vide lorsque l'une des relations réelles
        existe en base.
        """
        if self.patient_id and self.patient:
            return self.patient.nom or ('Patient #%s' % self.patient_id)
        consultation = self.consultation
        if consultation is None and self.passage_id and self.passage:
            consultation = self.passage.consultation
        if consultation is not None:
            return (getattr(consultation, 'numero_fiche_affiche', None)
                    or ('Consultation #%s' % consultation.id))
        if self.passage_id and self.passage:
            return 'Passage #%s' % self.passage_id
        destinations = []
        if self.transfert_id and self.transfert and self.transfert.service:
            destinations.append(self.transfert.service.designation
                                or ('Service #%s' % self.transfert.service_id))
        if self.sirccussal_id and self.sirccussal:
            destinations.append(self.sirccussal.designation
                                or ('Succursale #%s' % self.sirccussal_id))
        if destinations:
            return ' — '.join(destinations)
        return '—'

    def __str__(self):
        return ('%s × %s — %s' % (
            self.article.designation if self.article else 'Produit',
            self.quantite,
            self.patient.nom if self.patient else 'Sans patient'))


class ModificationConsommation(models.Model):
    """Trace d'une correction de consommation (tâche 145, étape 7)."""
    consommation = models.ForeignKey(
        ConsommationAccessoire, on_delete=models.CASCADE,
        related_name='modifications', verbose_name="Consommation")
    details = models.JSONField(default=dict,
                               verbose_name="Anciennes et nouvelles valeurs")
    motif = models.CharField(max_length=250, blank=True, null=True,
                             verbose_name="Motif de la correction")
    user = models.ForeignKey(CustomUser, on_delete=models.SET_NULL,
                             null=True, blank=True, verbose_name="Utilisateur")
    date = models.DateTimeField(default=timezone.now, verbose_name="Date")

    class Meta:
        verbose_name = "Modification de consommation"
        verbose_name_plural = "Modifications de consommation"
        ordering = ['-date', '-id']

    def save(self, *args, **kwargs):
        if self.motif:
            self.motif = self.motif.upper()
        super().save(*args, **kwargs)


class Transfert(TimespantedModel):
    """Le déplacement ACTIF d'un patient (tâche 53, §16 et §17).

    Jusqu'ici cette ligne ne portait que la consultation, un motif, un
    commentaire et le destinataire : elle ne disait ni s'il s'agissait d'un
    transfert interne ou d'un envoi vers un hôpital (il fallait croiser
    `historique_Transfert`, ou deviner par `Medecin.Specialite == 'HOPITAL'`),
    ni de quelle étape ni de quelle venue la décision était venue.

    NOTE SUR L'« ÉTABLISSEMENT » (§16) : il n'existe pas de modèle Hôpital, et
    il n'y en a pas besoin — un établissement extérieur EST une ligne `Medecin`
    de spécialité `HOPITAL`. Le champ `medecin` ci-dessous le désigne donc sans
    qu'aucun modèle nouveau soit créé, et le cloisonnement par société reste
    celui du `Medecin` (qui porte ou non une succursale).
    """
    consult = models.ForeignKey(Consultation, on_delete=models.SET_NULL, null=True)
    comment = models.CharField(max_length=500, blank=True, null=True, verbose_name="Commentaire")
    motif = models.CharField(max_length=250, blank=True, null=True)
    medecin = models.ForeignKey(Medecin, on_delete=models.SET_NULL, null=True, verbose_name="Médecin destinataire")
    # NOM LIBRE DE L'HÔPITAL EXTERNE (option « Autre » du transfert externe).
    # Distinct de `medecin` : aucun médecin/utilisateur fictif n'est créé.
    hopital_externe = models.CharField(
        max_length=150, blank=True, null=True,
        verbose_name="Nom de l'hôpital externe")
    # NATURE DU MOUVEMENT, portée par la ligne active comme par l'historique.
    # `default='INTERNE'` : c'est la valeur VRAIE des transferts antérieurs — la
    # migration de données, elle, reprise le type réel depuis
    # `historique_Transfert` quand la trace existe, et retient « EXTERNE » quand
    # le destinataire est un hôpital. Aucune donnée existante n'est inventée.
    type_mouvement = models.CharField(max_length=20, choices=TYPES_MOUVEMENT,
                                      default='INTERNE', verbose_name="Type de mouvement")
    # TRACE INTER-SUCCURSALE : les deux succursales restent figées sur la ligne
    # de transfert, même si l'une d'elles est renommée ou si le médecin change
    # ensuite de site. Nullables pour les transferts antérieurs.
    succursale_origine = models.ForeignKey(
        'parametrage.Sirccussal', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='transferts_origine', verbose_name="Succursale d'origine")
    succursale_cible = models.ForeignKey(
        'parametrage.Sirccussal', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='transferts_cible', verbose_name="Succursale cible")
    # ÉTAPE de consultation qui a produit la décision de transférer. Nullable :
    # les transferts décidés à l'accueil, ou antérieurs à ce champ, n'en ont pas.
    etape = models.ForeignKey('ConsultationEtape', on_delete=models.SET_NULL,
                              null=True, blank=True, related_name='transferts',
                              verbose_name="Étape de consultation")
    # VENUE pendant laquelle le transfert a été décidé. Sans elle, on saurait
    # qu'un patient a été transféré, jamais à quelle occasion.
    passage = models.ForeignKey('Passage', on_delete=models.SET_NULL,
                                null=True, blank=True, related_name='transferts',
                                verbose_name="Passage (venue)")
    # CONSULTATION ENFANT ouverte par ce transfert, quand il a clôturé l'épisode
    # au lieu de ne faire que changer de médecin. Sa PRÉSENCE est ce qui
    # distingue les deux cas du §15 — un fait enregistré, et non un libellé à
    # interpréter. `SET_NULL` : supprimer la consultation enfant ne doit pas
    # effacer la trace du transfert qui l'a créée.
    consult_cible = models.ForeignKey(Consultation, on_delete=models.SET_NULL,
                                      null=True, blank=True,
                                      related_name='transferts_entrants',
                                      verbose_name="Consultation ouverte (clôture)")

    class Meta:
        verbose_name = "Transfert"
        verbose_name_plural = "Transferts"
        indexes = [
            models.Index(fields=['sirccussal', 'consult']),
            models.Index(fields=['sirccussal', 'medecin']),
            models.Index(fields=['sirccussal', 'type_mouvement']),
        ]
    
    def __str__(self):
        return f"Transfert {self.consult} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"
      
class historique_Transfert(TimespantedModel):
    consult = models.ForeignKey(Consultation, on_delete=models.SET_NULL, null=True)
    comment = models.CharField(max_length=500, blank=True, null=True, verbose_name="Commentaire")
    motif = models.CharField(max_length=250, blank=True, null=True)
    past_medecin = models.ForeignKey(Medecin, on_delete=models.SET_NULL, null=True, verbose_name="past médecin", related_name="historique_transfert_past")
    actuel_medecin = models.ForeignKey(Medecin, on_delete=models.SET_NULL, null=True, verbose_name="actuel medecin", related_name="historique_transfert_actuel")
    hopital_externe = models.CharField(
        max_length=150, blank=True, null=True,
        verbose_name="Nom de l'hôpital externe")
    # Sans ce champ, les trois façons de déplacer un patient (réorientation par
    # la réception, transfert interne, transfert externe) étaient indiscernables
    # en base — seul `Medecin.Specialite == 'HOPITAL'` laissait deviner l'externe.
    type_mouvement = models.CharField(max_length=20, choices=TYPES_MOUVEMENT,
                                      default='INTERNE', verbose_name="Type de mouvement")
    succursale_origine = models.ForeignKey(
        'parametrage.Sirccussal', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='historique_transferts_origine',
        verbose_name="Succursale d'origine")
    succursale_cible = models.ForeignKey(
        'parametrage.Sirccussal', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='historique_transferts_cible',
        verbose_name="Succursale cible")

    class Meta:
        verbose_name = "Historique_Transfert"
        verbose_name_plural = "Historique_Transferts"
        indexes = [
            models.Index(fields=['sirccussal', 'consult']),
            models.Index(fields=['sirccussal', 'actuel_medecin','past_medecin']),
            models.Index(fields=['sirccussal', 'type_mouvement']),
        ]
    
    def __str__(self):
        return f"Transfert {self.consult} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"

class DecisionConsultation(TimespantedModel):
    """Référentiel des décisions médicales finales (administré sans code)."""
    code = models.CharField(max_length=50, blank=True, null=True, verbose_name="Code")
    designation = models.CharField(max_length=150, blank=True, null=True, verbose_name="Désignation")
    description = models.TextField(blank=True, null=True, verbose_name="Description")
    ordre = models.PositiveIntegerField(default=0, verbose_name="Ordre")
    actif = models.BooleanField(default=True, verbose_name="Actif")
    exige_emplacement = models.BooleanField(
        default=False,
        verbose_name="Patient conservé à l'établissement",
        help_text="Si actif, la prescription exige un emplacement (observation/hospitalisation).")

    class Meta:
        verbose_name = "Décision de consultation"
        verbose_name_plural = "Décisions de consultation"
        ordering = ['ordre', 'id']

    def __str__(self):
        return f"{self.designation or self.code or 'Décision'} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"

statut_emplacement = (
    ('LIBRE', 'Libre'),
    ('OCCUPE', 'Occupé'),
)

class Emplacement(TimespantedModel):
    """Référentiel des emplacements (chambre/lit) pour les patients conservés."""
    reference = models.CharField(max_length=50, blank=True, null=True, verbose_name="Référence")
    designation = models.CharField(max_length=150, blank=True, null=True, verbose_name="Désignation")
    chambre = models.CharField(max_length=50, blank=True, null=True, verbose_name="Chambre")
    lit = models.CharField(max_length=50, blank=True, null=True, verbose_name="Lit")
    statut = models.CharField(max_length=10, choices=statut_emplacement, default='LIBRE', verbose_name="Statut")

    class Meta:
        verbose_name = "Emplacement"
        verbose_name_plural = "Emplacements"
        ordering = ['reference', 'id']

    def __str__(self):
        return f"{self.designation or self.reference or 'Emplacement'}{' - ' + self.chambre if self.chambre else ''}{' - ' + self.lit if self.lit else ''} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"

    @property
    def libelle(self):
        if self.designation:
            return self.designation
        parts = [p for p in [self.reference, self.chambre, self.lit] if p]
        return ' — '.join(parts)

class TypeTraitement(TimespantedModel):
    """Référentiel des types de traitement (séjour, ambulatoire, …).

    Remplace les choix FIGÉS dans le code (`TYPE_TRAITEMENT` sur la prescription,
    `type_traitement == 'SEJOUR'` pour exiger un emplacement) : ajouter un type ne
    doit plus demander ni modification de code ni migration.

    `exige_emplacement` porte la règle métier qui était codée en dur : un séjour
    suppose une chambre (lit) et la feuille de surveillance. Elle devient une
    propriété du référentiel, donc réglable, et le code ne connaît plus aucun
    libellé de type.
    """
    code = models.CharField(max_length=50, blank=True, null=True, verbose_name="Code")
    designation = models.CharField(max_length=150, blank=True, null=True, verbose_name="Désignation")
    description = models.TextField(blank=True, null=True, verbose_name="Description")
    ordre = models.PositiveIntegerField(default=0, verbose_name="Ordre")
    actif = models.BooleanField(default=True, verbose_name="Actif")
    exige_emplacement = models.BooleanField(
        default=False, verbose_name="Exige un emplacement (chambre/lit)",
        help_text="Le patient est conservé à l'établissement : la prescription exige "
                  "alors une chambre, et le séjour passe par la feuille de surveillance.")
    facturable = models.BooleanField(
        default=True, verbose_name="Type de traitement facturable",
        help_text="Décoché, les soins de ce type ne sont pas transmis à la facturation.")

    class Meta:
        verbose_name = "Type de traitement"
        verbose_name_plural = "Types de traitement"
        ordering = ['ordre', 'id']
        indexes = [
            models.Index(fields=['sirccussal', 'actif', 'ordre']),
        ]

    def __str__(self):
        return (self.designation or self.code or 'Type de traitement') + (
            ' - %s' % self.sirccussal.designation if self.sirccussal else '')


class PrescriptionMedicale(TimespantedModel):
    """Feuille de prescription médicale liée à une consultation (après son terme)."""
    consultation = models.ForeignKey(Consultation, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='prescriptions', verbose_name="Consultation")
    # VENUE pendant laquelle la prescription a été faite. Une consultation peut
    # durer plusieurs visites ; sans ce lien, on savait qu'une prescription
    # appartenait à l'épisode, jamais à quelle venue. Nullable : les
    # prescriptions antérieures restent au niveau de l'épisode, et une
    # prescription faite un jour sans nouvelle venue n'en a pas non plus.
    passage = models.ForeignKey('Passage', on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='prescriptions', verbose_name="Passage (venue)")
    # ÉTAPE de consultation qui a produit la prescription. Le médecin prescrit
    # DEPUIS une étape (« Proposer un traitement ») ; sans ce lien, l'origine
    # était perdue et l'ordonnance ne pouvait pas dire d'où elle venait. Le
    # précédent est `historique_diag.etape`, ajouté pour la même raison côté
    # diagnostic. Nullable : les prescriptions antérieures n'en ont pas, et une
    # prescription saisie hors étape n'en a pas non plus.
    etape = models.ForeignKey('ConsultationEtape', on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='prescriptions', verbose_name="Étape de consultation")
    date_prescription = models.DateTimeField(default=timezone.now, verbose_name="Date et heure")
    prescription = models.TextField(blank=True, null=True, verbose_name="Prescription médicale")
    medecin = models.ForeignKey(Medecin, on_delete=models.SET_NULL, null=True, blank=True,
                                verbose_name="Médecin prescripteur")
    infirmiere = models.ForeignKey('parametrage.CustomUser', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='prescriptions_infirmiere', verbose_name="Infirmière responsable")
    emplacement = models.ForeignKey(Emplacement, on_delete=models.SET_NULL, null=True, blank=True,
                                    verbose_name="Emplacement")
    # Type de traitement choisi par le médecin (pré-rempli depuis la décision).
    # Reste identifiable à la consultation comme à l'administration.
    #
    # C'est une CLÉ vers le référentiel, et non plus un texte à choix figés : le
    # type existant garde sa ligne, et la migration qui a introduit cette clé a
    # créé le référentiel à partir des valeurs déjà enregistrées (`SEJOUR`,
    # `AMBULATOIRE`) sans rien perdre.
    #
    # `PROTECT` : un type utilisé par une ordonnance ne se SUPPRIME pas — on le
    # désactive (`actif=False`). Effacer la ligne viderait la clé des
    # prescriptions passées et perdrait l'information affichée sur les documents.
    type_traitement = models.ForeignKey('TypeTraitement', on_delete=models.PROTECT,
                                        null=True, blank=True,
                                        related_name='prescriptions',
                                        verbose_name="Type de traitement")

    class Meta:
        verbose_name = "Prescription médicale"
        verbose_name_plural = "Prescriptions médicales"
        ordering = ['-date_prescription', '-id']
        indexes = [
            models.Index(fields=['consultation']),
            models.Index(fields=['passage']),
        ]

    @property
    def delegation_recue(self):
        """Dernière délégation qui a effectivement installé l'infirmière actuelle."""
        for delegation in self.delegations.all():
            if (delegation.infirmiere_destinataire_id
                    and delegation.infirmiere_destinataire_id
                    == self.infirmiere_id):
                return delegation
        return None

    def __str__(self):
        return f"Prescription {self.consultation_id or '-'} - {self.medecin.Nom if self.medecin else 'N/A'}"


class DelegationPrescription(TimespantedModel):
    """TRANSFERT NOMINATIF d'une prescription entre deux infirmières.

    Une seule prescription peut changer plusieurs fois de responsable : chaque
    ligne garde l'origine, la destination, le motif, l'auteur de la confirmation
    et la date. L'état courant reste `PrescriptionMedicale.infirmiere` ; cette
    table est l'HISTORIQUE, jamais une seconde source de vérité.
    """
    prescription = models.ForeignKey(
        PrescriptionMedicale, on_delete=models.CASCADE,
        related_name='delegations', verbose_name="Prescription")
    infirmiere_origine = models.ForeignKey(
        'parametrage.CustomUser', on_delete=models.SET_NULL, null=True,
        blank=True, related_name='+', verbose_name="Infirmière d'origine")
    infirmiere_destinataire = models.ForeignKey(
        'parametrage.CustomUser', on_delete=models.SET_NULL, null=True,
        blank=True, related_name='+', verbose_name="Infirmière destinataire")
    motif = models.CharField(max_length=250, blank=True, null=True,
                             verbose_name="Motif de la délégation")
    confirme_par = models.ForeignKey(
        'parametrage.CustomUser', on_delete=models.SET_NULL, null=True,
        blank=True, related_name='+', verbose_name="Confirmé par")
    date_delegation = models.DateTimeField(default=timezone.now,
                                           verbose_name="Déléguée le")

    class Meta:
        verbose_name = "Délégation de prescription"
        verbose_name_plural = "Délégations de prescription"
        ordering = ['-date_delegation', '-id']
        indexes = [
            models.Index(fields=['prescription', 'date_delegation']),
            models.Index(fields=['infirmiere_destinataire', 'date_delegation']),
        ]

    def __str__(self):
        return '%s : %s → %s' % (
            self.prescription_id,
            self.infirmiere_origine_id or '—',
            self.infirmiere_destinataire_id or '—')


# Moments d'administration possibles d'une ligne (structure EXTENSIBLE :
# ajouter un code ici suffit pour de nouvelles fréquences).
MOMENTS_ADMINISTRATION = (
    ('MATIN', 'Matin'),
    ('MIDI', 'Midi'),
    ('SOIR', 'Soir'),
)

# HEURE DE FIN de chaque moment : passé cette heure, l'administration attendue
# est en RETARD.
#
# Aucune heure n'existait en base — un moment n'était qu'un libellé (« Matin »),
# et une occurrence attendue n'avait donc qu'une DATE. Or toute la règle
# « échéance dépassée » a besoin d'un instant limite : c'est lui qui distingue
# une dose donnée à l'heure d'une dose donnée en retard.
#
# Posé ici, en clair et en un seul endroit : le jour où les horaires de tournée
# changeront, c'est la seule ligne à reprendre. Une entrée ABSENTE vaut « aucune
# échéance connue » — l'occurrence n'est alors jamais considérée en retard,
# plutôt que de l'être à tort.
ECHEANCES_MOMENT = {
    'MATIN': _time(12, 0),
    'MIDI': _time(15, 0),
    'SOIR': _time(21, 0),
}

# Profondeur maximale du rattrapage des jours écoulés.
#
# L'écran matérialise les occurrences des jours passés pour pouvoir les solder
# (voir `assurer_occurrences_ecoulees`) — un jour jamais affiché n'en aurait
# aucune, et la tournée oubliée resterait invisible. Sans borne, ce rattrapage
# remonterait à l'ORIGINE de chaque prescription : un superutilisateur, qui voit
# toutes les prescriptions de l'établissement, déclencherait l'écriture de
# dizaines de milliers de lignes au premier affichage.
#
# 90 jours couvre largement une tournée oubliée qu'on veut encore rattraper. Le
# passé plus ancien n'est pas perdu : il reste consultable en choisissant SA
# DATE dans l'écran, qui le matérialise alors pour ce seul jour.
RETARD_MAX_JOURS = 90


def echeance_moment(moment, jour):
    """Instant limite d'un moment pour un jour donné, ou None si inconnu.

    L'instant est rendu « aware » (le projet est en `USE_TZ = True`) : comparer
    un instant naïf à `timezone.now()` lèverait une erreur, et comparer deux
    instants d'horodatages différents donnerait un résultat faux.
    """
    heure = ECHEANCES_MOMENT.get(moment)
    if heure is None or jour is None:
        return None
    return timezone.make_aware(_datetime.combine(jour, heure))


def _moments_pour_frequence(frequence):
    """Retourne la liste ordonnée des moments valides d'une fréquence.

    Ex. 'MATIN,SOIR' -> ['MATIN', 'SOIR'] ; inconnu ignoré.
    """
    if not frequence:
        return []
    codes = {c[0] for c in MOMENTS_ADMINISTRATION}
    return [c.strip().upper() for c in str(frequence).split(',') if c.strip().upper() in codes]


class PrescriptionLigne(TimespantedModel):
    """Une ligne de traitement d'une prescription médicale.

    Une prescription = conteneur ; chaque ligne (médicament/traitement) est
    indépendante, traçable et porte ses propres informations.
    """
    prescription = models.ForeignKey(PrescriptionMedicale, on_delete=models.CASCADE,
                                     related_name='lignes', verbose_name="Prescription")
    # Référentiel pharmacie (`gestionstock.Farticle`, table FARTICLE). Facultatif :
    # le médecin peut prescrire un produit absent du référentiel.
    #
    # `medicament` reste la copie FIGÉE du libellé prescrit : c'est lui qui est
    # affiché sur les écrans de suivi et IMPRIMÉ sur la prescription. Le
    # renommage d'un article ne doit pas réécrire une ordonnance passée. `produit`
    # est la source de vérité pour l'analyse et les rapprochements.
    produit = models.ForeignKey('gestionstock.Farticle', on_delete=models.SET_NULL,
                                null=True, blank=True, related_name='lignes_prescription',
                                verbose_name="Produit (référentiel pharmacie)")
    medicament = models.CharField(max_length=255, blank=True, null=True, verbose_name="Médicament / traitement")
    quantite = models.CharField(max_length=100, blank=True, null=True, verbose_name="Quantité")
    posologie = models.CharField(max_length=255, blank=True, null=True, verbose_name="Posologie")
    frequence = models.CharField(max_length=100, blank=True, null=True, verbose_name="Fréquence / moments",
                                 help_text="Codes séparés par des virgules (extensible) : MATIN, MIDI, SOIR")
    duree_jours = models.PositiveIntegerField(default=1, verbose_name="Durée (jours)")
    # QUAND l'administration commence. Vide = le jour de la prescription, ce qui
    # est le cas de toutes les lignes antérieures à ce champ : elles gardent donc
    # exactement le calcul d'avant.
    #
    # Le médecin peut prescrire une FENÊTRE THÉRAPEUTIQUE avant de commencer
    # (« commencer dans deux jours »). Sans ce champ, le système croyait le
    # traitement commencé le jour même : il réclamait des doses qui n'étaient pas
    # encore dues, et déclarait « en retard » des journées qui n'avaient pas
    # commencé.
    debut_le = models.DateField(null=True, blank=True, verbose_name="Début de l'administration",
                                help_text="Vide = le jour de la prescription.")
    # TOUS LES COMBIEN DE JOURS une prise est due. 1 = chaque jour, c'est-à-dire
    # le comportement historique — et la valeur de toutes les lignes existantes.
    #
    # Un moment coché disait auparavant « une prise CHAQUE jour » : « un jour sur
    # deux » était inexprimable. Le médecin devait choisir entre créer le double
    # de doses (durée 6) ou des prises consécutives au lieu d'un jour sur deux
    # (durée 3). Dans les deux cas, la prescription papier et le système ne
    # disaient pas la même chose.
    intervalle_jours = models.PositiveIntegerField(
        default=1, verbose_name="Intervalle (jours entre deux prises)",
        help_text="1 = une prise chaque jour. 2 = un jour sur deux.")
    remarques = models.TextField(blank=True, null=True, verbose_name="Remarques")
    # FORME / UNITÉ du produit prescrit : « cp », « ml », « flacon »…
    #
    # Elle manquait, et le médecin devait la retaper dans le champ du nom
    # (« PARACETAMOL 500mg cp »). Le référentiel la porte déjà — c'est
    # `Farticle.emballageu` / `emballagee`, tous deux vers `Femballage` (dont le
    # verbose_name est justement « Unité ») — mais rien ne la recopiait sur
    # l'ordonnance, qui est pourtant le document où elle se lit.
    #
    # `SET_NULL` et non `CASCADE` : retirer une unité du référentiel ne doit pas
    # emporter les lignes d'ordonnance qui la portent — même raisonnement que
    # `Farticle.emballageu`. `null=True` : toutes les lignes antérieures restent
    # valides, sans valeur inventée ; la migration ne remplit rien.
    #
    # Une CLÉ, et non une copie figée comme `medicament` : un libellé d'article
    # est un nom propre, qu'un renommage ne doit pas réécrire sur une ordonnance
    # passée ; une unité est une mesure générique, et garder le lien permet de la
    # filtrer et de la comparer.
    emballage = models.ForeignKey('gestionstock.Femballage', on_delete=models.SET_NULL,
                                  null=True, blank=True, verbose_name="Forme / unité")
    # MODE D'ADMINISTRATION — le traitement est-il une INJECTION ? (tâche 52)
    #
    # Cette information n'existait nulle part : `Farticle` n'a aucun champ qui
    # décrive la voie d'administration, `TYPEARTICLE` est vide sur les trente
    # articles du catalogue, `Fclasse` qualifie la VALEUR (A/B/C) et `Femballage`
    # l'unité (cp, flacon). Le suivi ne pouvait donc pas distinguer une injection
    # d'un comprimé.
    #
    # `default=False` : « non injectable ». C'est la valeur VRAIE des lignes
    # existantes — aucune n'est marquée aujourd'hui — et elle garantit qu'aucun
    # traitement ancien n'est artificiellement pris pour une injection. La colonne
    # est ajoutée par PostgreSQL avec sa valeur par défaut, SANS réécrire les
    # lignes : aucune donnée n'est touchée.
    injectable = models.BooleanField(default=False, verbose_name="Injection",
                                     help_text="Traitement administré par injection.")

    # PROPOSITION D'UN MÉDICAMENT ABSENT DU CATALOGUE (chantier prescriptions).
    # La ligne reste une ligne de prescription ; elle ne crée AUCUN produit et
    # ne produit aucun mouvement de stock. Les informations descriptives sont
    # figées sur la ligne, comme le libellé médicament.
    est_proposition = models.BooleanField(
        default=False, verbose_name="Proposition hors catalogue",
        help_text="Médicament proposé par le médecin, absent du référentiel.")
    propose_dosage = models.CharField(max_length=100, blank=True, null=True,
                                      verbose_name="Dosage proposé")
    propose_forme = models.CharField(max_length=100, blank=True, null=True,
                                     verbose_name="Forme pharmaceutique proposée")
    propose_presentation = models.CharField(max_length=150, blank=True, null=True,
                                            verbose_name="Présentation proposée")

    class Meta:
        verbose_name = "Ligne de prescription"
        verbose_name_plural = "Lignes de prescription"
        ordering = ['id']
        indexes = [
            models.Index(fields=['prescription']),
        ]

    def __str__(self):
        return f"Ligne #{self.id} - {self.medicament or ''}"

    def liste_moments(self):
        """Moments de la journée (ex. ['MATIN', 'SOIR']) — source de vérité."""
        return _moments_pour_frequence(self.frequence)

    @property
    def nb_administrations_par_jour(self):
        """Nombre d'administrations attendues par jour (1 moment = 1 administration)."""
        return len(self.liste_moments())

    def jours_dus(self):
        """DATES auxquelles une administration est attendue, dans l'ordre.

        SOURCE DE VÉRITÉ UNIQUE de « quels jours ce traitement attend-il quelque
        chose ». Tout le reste en dérive : fin de traitement, appartenance d'un
        jour, rang affiché, nombre d'administrations attendues, matérialisation
        des occurrences, soldage automatique des retards.

        C'est ce qui manquait : une dizaine d'endroits recalculaient chacun
        « début + durée », et le moindre facteur ajouté — un décalage de début,
        un intervalle entre deux prises — les faisait diverger les uns des
        autres sans que rien ne le signale.

        Trois facteurs composent la liste :

          * `debut_le`     — ou, à défaut, le jour de la prescription ;
          * `duree_jours`  — la FENÊTRE, en jours calendaires (« 6 jours ») ;
          * `intervalle_jours` — le pas entre deux prises (« un jour sur deux »).

        « 6 jours, un jour sur deux » donne donc J1, J3, J5 — trois prises dans
        une fenêtre de six jours. La durée décrit la période pendant laquelle le
        patient est sous traitement, comme sur une ordonnance ; c'est le pas qui
        dit à quelle fréquence.

        Un pas supérieur à la fenêtre ne donne qu'une seule prise, le premier
        jour : c'est le sens d'une prescription « une fois, dans N jours ».

        MÉMORISÉE sur l'instance, et recalculée si l'un des trois facteurs
        change. Ce n'est pas une optimisation de confort : un écran de suivi
        appelle cette méthode une dizaine de fois par ligne (rang affiché,
        journées gérées, avancement, matérialisation), et une prescription de
        longue durée — « 1010 jours » existe en base — faisait alors payer mille
        itérations à chacun de ces appels. Le cache est indexé sur les TROIS
        valeurs qui composent la liste, donc une ligne modifiée puis relue
        obtient bien la nouvelle, jamais l'ancienne.
        """
        cle = (self.debut_le, self.duree_jours, self.intervalle_jours)
        if getattr(self, '_jours_dus_cle', None) == cle:
            return self._jours_dus_cache

        debut = self.date_debut()
        if not debut:
            jours = []
        else:
            total = max(1, self.duree_jours or 1)
            pas = max(1, self.intervalle_jours or 1)
            fin = debut + timedelta(days=total - 1)
            jours, jour = [], debut
            while jour <= fin:
                jours.append(jour)
                if pas == 1:
                    # Le cas courant (et celui de toutes les lignes existantes) :
                    # on avance d'un jour.
                    if len(jours) >= total:
                        break
                    jour = jour + timedelta(days=1)
                else:
                    jour = jour + timedelta(days=pas)

        self._jours_dus_cache = jours
        self._jours_dus_cle = cle
        return jours

    def nb_administrations_attendues(self, duree_jours=None):
        """Total d'administrations attendues sur la durée du traitement.

        `duree_jours` reste accepté pour les appelants qui simulent une autre
        durée ; il ne s'applique qu'au cas « une prise par jour ».
        """
        if duree_jours and duree_jours != (self.duree_jours or 1):
            return self.nb_administrations_par_jour * max(1, duree_jours)
        return self.nb_administrations_par_jour * len(self.jours_dus())

    def date_fin(self):
        """Dernier jour de la FENÊTRE prescrite.

        C'est la fin de la période couverte, et non forcément le dernier jour
        d'une prise : « 6 jours, un jour sur deux » se termine le 6e jour, la
        dernière prise ayant eu lieu le 5e. Les deux notions sont distinctes, et
        c'est la fenêtre qui borne ce que la prescription autorise.
        """
        debut = self.date_debut()
        if not debut:
            return None
        return debut + timedelta(days=max(1, self.duree_jours or 1) - 1)

    def dans_la_duree(self, jour):
        """Le jour demandé tombe-t-il dans la FENÊTRE prescrite ?

        C'est la borne de ce que la prescription autorise — un acte enregistré
        hors de cette fenêtre est refusé par le serveur. Elle ne dit PAS si une
        prise est due ce jour-là : c'est `jours_dus()` qui le dit. Un jour creux
        d'un traitement « un jour sur deux » reste dans la fenêtre, et un acte y
        reste donc possible.

        Une ligne sans date de début connue (prescription sans date) n'a pas de
        borne : on ne refuse rien plutôt que de refuser à tort.
        """
        fin = self.date_fin()
        if fin is None:
            return True
        debut = self.date_debut()
        return debut <= jour <= fin

    def est_active(self, jour=None):
        """Ce traitement est-il encore ACTIF à cette date ? (tâche 55)

        Sépare, dans le suivi, les traitements qui vivent encore de ceux qui sont
        derrière nous. Un traitement terminé quitte les vues ACTIVES et reste
        ENTIER dans l'historique et dans la relève : rien n'est supprimé, rien
        n'est modifié, et ses statuts déjà enregistrés restent lisibles.

        TROIS FACTEURS, et aucun n'est inventé — les trois viennent de la logique
        déjà en place :

          * la PÉRIODE A-T-ELLE COMMENCÉ ? (`date_debut()`). Une prescription
            dont la fenêtre démarre dans six jours n'a rien à faire dans la
            tournée d'aujourd'hui : on ne peut pas administrer un traitement qui
            n'a pas commencé. Elle y entrera le jour venu, d'elle-même, et reste
            entière dans l'historique en attendant. C'est le cas d'une FENÊTRE
            THÉRAPEUTIQUE (« commencer dans deux jours »), que le médecin pose
            volontairement ;

          * la FENÊTRE est-elle RÉVOLUE ? (`date_fin()`). Sans ce facteur, un
            traitement fini depuis plus de `RETARD_MAX_JOURS` ne quitterait
            JAMAIS la tournée : ses jours, antérieurs au plancher de rattrapage,
            ne sont jamais matérialisés par `assurer_occurrences_ecoulees`, donc
            `jours_geres()` reste à zéro et le statut dit « en cours »
            indéfiniment. Côté médecin, qui ne solde rien, le même défaut
            afficherait ses moments comme « hors planning, à faire » — sur un
            traitement terminé il y a deux ans ;

          * le STATUT est-il `TERMINE` ? (`suivi_jours()`, la même source que le
            badge affiché par les écrans). Ce facteur est nécessaire : une
            prescription d'un seul jour, entièrement administrée aujourd'hui, est
            terminée alors que sa fenêtre court encore.

        L'ORDRE DES TESTS EST DÉLIBÉRÉ : les deux BORNES d'abord, parce qu'elles
        se calculent sans interroger la base. Sur les données réelles, 35 lignes
        sur 38 ont une fenêtre révolue — les interroger sur `jours_geres()`
        coûterait une requête chacune pour rien.

        `jour` par défaut : aujourd'hui. Aucune méthode existante n'est modifiée
        ici — `dans_la_duree` (la fenêtre), `jours_dus` (les jours attendus) et
        `suivi_jours` (le statut) gardent exactement leur sens. Cela compte : des
        chemins d'ÉCRITURE les recombinent (`obs_lignes_moment`,
        `rapport_infirmier_enregistrer`).

        Une ligne dont une borne n'est pas calculable n'est écartée par cette
        borne : on ne refuse rien sur ce qu'on ne sait pas dater, comme dans
        `dans_la_duree`.
        """
        jour = jour or timezone.localdate()
        debut = self.date_debut()
        if debut is not None and debut > jour:
            return False
        fin = self.date_fin()
        if fin is not None and fin < jour:
            return False
        return self.suivi_jours()['statut'] != 'TERMINE'

    def a_des_actes(self):
        """Cette ligne a-t-elle reçu au moins UN ACTE ? (un événement de suivi)

        SOURCE DE VÉRITÉ UNIQUE du verrou d'administration — « une ordonnance
        déjà servie ne se réécrit plus » (tâche 38). Elle regardait auparavant
        l'existence d'une OCCURRENCE (`administrations.exists()`) : or une
        occurrence est matérialisée dès qu'un jour du traitement est AFFICHÉ, et
        pas seulement administré. Toute ligne dont le jour avait été ouvert était
        donc verrouillée, même sans le moindre soin, et le message annonçait
        « a déjà été administré (1 acte(s)) » sur une ligne jamais servie.

        Un ACTE, c'est un `SuiviAdministration` : le journal de ce qui a été
        déclaré (effectué, non effectué, repris). Tant qu'il n'y en a aucun, la
        ligne n'est qu'une INTENTION, et le médecin doit pouvoir la corriger.
        """
        return self.administrations.filter(suivi__isnull=False).exists()

    def nb_actes(self):
        """Combien d'occurrences de cette ligne portent un acte — le nombre que
        le message de refus annonce (« a déjà été administré (N acte(s)) »).

        On compte les OCCURRENCES servies, et non les événements : une reprise
        ajoute un événement à la même occurrence, et la compter deux fois ferait
        croire à deux soins.
        """
        return self.administrations.filter(suivi__isnull=False).count()

    def moment_est_effectue(self, jour, moment):
        """Ce moment de ce jour a-t-il déjà été administré (EFFECTUE) ?

        SOURCE DE VÉRITÉ UNIQUE de la règle « un moment ne s'administre qu'une
        fois » : les vues d'écriture (suivi des traitements, fiche d'observation)
        appellent toutes cette méthode, faute de quoi elles divergeraient.

        Un EFFECTUE ne se rejoue JAMAIS. Un NON_EFFECTUE, lui, ne bloque pas :
        la relève doit pouvoir reprendre un soin déclaré non fait.
        """
        adm = self.administrations.filter(date=jour, moment=moment).first()
        return bool(adm and adm.statut_courant == 'EFFECTUE')

    def segments_administration(self):
        """Les administrations attendues, DANS L'ORDRE, avec leur statut réel.

        Sert à COLORER la barre de progression, segment par segment : vert pour
        un acte fait, rouge pour un acte définitivement manqué, gris pour ce qui
        reste à venir. Une barre d'une seule couleur obligeait à deviner POURQUOI
        elle n'avançait pas — un oubli d'hier et une prise de demain s'y
        ressemblaient.

        L'ordre est celui du temps (date, moment, ordre) : la barre se lit de
        gauche à droite comme la vie du traitement.

        Les occurrences NON ENCORE matérialisées (jours à venir) complètent la
        liste en « EN_ATTENTE » : la barre couvre toute la durée prescrite, pas
        seulement le passé.

        Pour une occurrence, c'est le DERNIER événement qui fait foi — une
        reprise corrige le constat automatique qui l'avait déclarée manquée.
        """
        from django.db.models import Prefetch
        existantes = list(
            self.administrations
            .prefetch_related(Prefetch(
                'suivi', queryset=SuiviAdministration.objects.order_by('date_heure', 'id')))
            .order_by('date', 'moment', 'ordre'))
        segments = []
        for a in existantes:
            suivis = list(a.suivi.all())
            segments.append(suivis[-1].statut if suivis else 'EN_ATTENTE')
        reste = max(0, self.nb_administrations_attendues() - len(segments))
        return segments + ['EN_ATTENTE'] * reste

    def administrations_effectuees(self):
        """Administrations dont le DERNIER événement est « effectué ».

        On compte les administrations, pas les événements : une administration
        corrigée après coup ne doit pas être comptée deux fois.
        """
        from django.db.models import OuterRef, Subquery
        dernier = (SuiviAdministration.objects
                   .filter(administration=OuterRef('pk'))
                   .order_by('-date_heure', '-id'))
        return (self.administrations
                .annotate(dernier_statut=Subquery(dernier.values('statut')[:1]))
                .filter(dernier_statut='EFFECTUE')
                .count())

    @property
    def progression(self):
        """Avancement sur la DURÉE PRESCRITE, et non sur la seule journée.

        Un traitement n'est pas terminé parce que les administrations du jour le
        sont : il le devient quand la durée prescrite est entièrement consommée.
        """
        attendu = self.nb_administrations_attendues()
        effectue = self.administrations_effectuees()
        return {
            'attendu': attendu,
            'effectue': effectue,
            'restant': max(0, attendu - effectue),
            'pourcentage': int(round(effectue * 100 / attendu)) if attendu else 0,
            # ÉTAT DE CHAQUE ADMINISTRATION, dans l'ordre — c'est lui qui colore
            # la barre. Le pourcentage ci-dessus ne compte que les actes faits :
            # une barre qui ne « bouge pas » ne dit pas si c'est un oubli ou une
            # échéance à venir. Les segments, eux, le disent.
            'segments': self.segments_administration(),
            # Un seul verdict de fin : celui des JOURS (cf. suivi_jours), qui
            # exige en plus que les administrations de la période soient gérées.
            'termine': self.suivi_jours()['statut'] == 'TERMINE',
        }

    def date_debut(self):
        """Premier jour d'administration.

        `debut_le` quand le médecin l'a fixé (« commencer dans deux jours »),
        sinon le jour de la prescription — le comportement d'avant, et celui de
        toutes les lignes qui n'ont pas de date de début explicite.
        """
        if self.debut_le:
            return self.debut_le
        if self.prescription and self.prescription.date_prescription:
            return self.prescription.date_prescription.date()
        return None

    def jour_courant(self, jour=None):
        """Où en est le patient dans ce traitement, pour le jour demandé.

        Renvoie DEUX repères, parce qu'ils divergent dès qu'il y a un
        intervalle, et que l'écran doit pouvoir dire l'un ET l'autre :

          * `numero` / `total` — le rang CALENDAIRE dans la fenêtre
            (« Jour 3 / 6 jours ») : où en est le patient dans sa période ;
          * `prise` / `prises` — le rang de la PRISE (« Prise 2 / 3 ») : ce qui
            a réellement été administré.

        « 6 jours, un jour sur deux » donne ainsi « Jour 3 / 6 » (calendaire) et
        « Prise 2 / 3 » (administrée) — deux vérités différentes, toutes deux
        justes. Les confondre était l'erreur que masquait l'absence
        d'intervalle : sans pas, les deux nombres coïncident toujours.

        À NE PAS CONFONDRE non plus avec `jours_geres()`, qui compte les
        journées SOLDÉES : un traitement dont la 2e prise a été oubliée affiche
        « Prise 3 / 3 » alors que 2 seulement sont gérées.

        `connu` est faux quand aucun rang ne peut être ANNONCÉ — l'écran n'affiche
        alors rien plutôt qu'un rang inventé. Deux cas, et un seul était couvert :

          * aucune date de début n'est calculable (`date_debut()` est None) ;
          * le jour demandé est ANTÉRIEUR au début de la fenêtre. La formule
            rendait alors un rang NÉGATIF, affiché tel quel : « Jour -5 / 1 jour »
            sur une prescription dont l'administration ne commence que dans six
            jours (une FENÊTRE THÉRAPEUTIQUE, ou un « commencer dans deux jours »
            posé par le médecin). Un rang négatif n'est pas un rang, c'est un
            défaut d'affichage — la tâche 57 le relève précisément.

        Ce qui SUIT la fenêtre n'est pas concerné : le rang reste annoncé, et
        c'est `jour_courant` qui le dit — un test s'appuie sur `numero > total`
        pour situer un traitement terminé derrière sa prescription (§2.4 de la
        tâche 42). Seul l'AVANT est masqué.
        """
        debut = self.date_debut()
        if not debut:
            return {'numero': None, 'total': max(1, self.duree_jours or 1),
                    'prise': None, 'prises': 0, 'du': False, 'connu': False}
        jour = jour or timezone.localdate()
        dus = self.jours_dus()
        total = max(1, self.duree_jours or 1)
        return {
            'numero': (jour - debut).days + 1,
            'total': total,
            'prise': (dus.index(jour) + 1) if jour in dus else None,
            'prises': len(dus),
            'du': jour in dus,
            'connu': jour >= debut,
        }

    def _jours_soldes(self, jusque=None):
        """JOURS DUS déjà SOLDÉS, jusqu'à `jusque` inclus (défaut : aujourd'hui).

        SOURCE UNIQUE de « quelles journées ont leur compte ». Elle rend
        l'ENSEMBLE des journées, et non leur nombre, parce que deux appelants en
        demandent deux choses différentes :

          * `jours_geres()` n'en veut que le NOMBRE ;
          * `suivi_jours()` doit savoir si les journées DERRIÈRE nous sont
            soldées ou non — c'est ce qui distingue un oubli d'un jour à venir.

        Un seul parcours des administrations sert donc les deux. Les séparer
        ferait diverger deux calculs qui prétendent dire la même chose, et
        l'écran afficherait deux vérités.

        Une journée est soldée quand CHAQUE moment attendu porte un statut final
        (effectué ou non effectué) — c'est la règle déjà appliquée par
        `ligne_etat_jour` (`finalise`). Un jour futur n'est jamais compté : on ne
        solde pas l'avenir. Et un jour creux d'un traitement à intervalle n'est
        pas dans `jours_dus()`, donc jamais compté non plus.
        """
        moments = self.liste_moments()
        if jusque is None:
            jusque = timezone.localdate()
        dus = [j for j in self.jours_dus() if j <= jusque]
        if not dus or not moments:
            return set()

        # Une seule requête : toutes les administrations de la ligne avec leur
        # dernier statut (None = aucun suivi -> en attente).
        #
        # On lit TOUTES celles de la ligne, et on écarte en Python celles qui ne
        # tombent pas un jour dû : `date__in=dus` envoyait une liste de la taille
        # de la prescription — mille valeurs pour un traitement de mille jours —
        # à chaque appel. Les administrations réellement en base restent peu
        # nombreuses (elles ne sont créées que pour les jours échus).
        from django.db.models import OuterRef, Subquery
        dernier = (SuiviAdministration.objects
                   .filter(administration=OuterRef('pk'))
                   .order_by('-date_heure', '-id'))
        dus_set = set(dus)
        par_jour = {}
        for jour, moment, statut in (self.administrations
                                     .annotate(dernier_statut=Subquery(dernier.values('statut')[:1]))
                                     .values_list('date', 'moment', 'dernier_statut')):
            if jour in dus_set:
                par_jour.setdefault(jour, {})[moment] = statut

        return {jour for jour in dus
                if all(par_jour.get(jour, {}).get(m) in ('EFFECTUE', 'NON_EFFECTUE')
                       for m in moments)}

    def jours_geres(self):
        """JOURS DUS dont toutes les administrations attendues sont gérées.

        Une journée est « gérée » quand chaque moment attendu porte un statut
        final (effectué ou non effectué) — c'est la règle déjà appliquée par
        `ligne_etat_jour` (`finalise`). On ne compte donc PAS des lignes
        d'administration, mais des journées réellement soldées ; un jour futur
        n'est jamais compté.

        Le parcours suit `jours_dus()` et non un intervalle de dates : sur un
        traitement « un jour sur deux », les jours creux ne sont pas des journées
        en retard, il n'y a rien à y solder. Les compter faisait apparaître un
        traitement de 6 jours comme éternellement incomplet.
        """
        return len(self._jours_soldes())

    def suivi_jours(self):
        """Jours restants et statut du traitement — source de vérité BACKEND.

        L'interface ne calcule rien : elle affiche ce que renvoie cette méthode.

        `total` compte les PRISES, et non les jours de la fenêtre : « 6 jours,
        un jour sur deux » attend 3 prises, et dire « 6 jours restants » quand
        trois prises restent serait faux. `duree_jours` reste renvoyé à part,
        pour que l'écran puisse rappeler la période prescrite.

        LE RESTE N'EST PAS TOUJOURS DEVANT, et c'est ce que cette méthode a
        longtemps confondu. `restants` compte tout ce qui n'a pas de statut
        final : les journées À VENIR comme les journées ÉCHUES jamais soldées.
        Les additionner faisait afficher « Dernier jour » et « 1 jour restant »
        sur une prescription d'UN SEUL JOUR, la veille — alors que son dernier
        jour était passé et qu'il ne restait rien à administrer, seulement une
        journée à solder.

        Deux clés séparent donc ce que l'écran doit dire :

          * `futurs`    — les jours dus APRÈS aujourd'hui : vraiment « restants » ;
          * `en_retard` — les jours dus AVANT aujourd'hui, sans statut final :
                          des oublis, que la relève sait reprendre.

        `restants` est conservé (il vaut la somme des deux PLUS la journée du
        jour si elle n'est pas soldée) : c'est la mesure « ce qui n'est pas
        géré », et des gabarits s'en servent encore.
        """
        aujourdhui = timezone.localdate()
        dus = self.jours_dus()
        prises = max(1, len(dus))
        soldes = self._jours_soldes()
        geres = min(len(soldes), prises)
        restants = max(0, prises - geres)

        futurs = sum(1 for j in dus if j > aujourdhui)
        en_retard = sum(1 for j in dus if j < aujourdhui and j not in soldes)

        if restants == 0:
            statut, libelle = 'TERMINE', 'Terminé'
        elif en_retard:
            # L'ACTION D'ABORD. Tant qu'une journée passée est restée sans
            # statut, c'est cela qu'il faut voir — même si aujourd'hui est le
            # dernier jour, et même si des jours restent à venir : la journée
            # oubliée, elle, ne se rattrapera pas toute seule.
            statut, libelle = 'NON_SOLDE', 'Non soldé'
        elif aujourdhui in dus and dus[-1] == aujourdhui:
            # « Dernier jour » ne se dit plus que lorsqu'il est VRAI : aujourd'hui
            # est le dernier jour dû par la prescription.
            statut, libelle = 'DERNIER_JOUR', 'Dernier jour'
        else:
            statut, libelle = 'EN_COURS', 'En cours'

        return {
            'total': prises,
            'geres': geres,
            'restants': restants,
            'futurs': futurs,
            'en_retard': en_retard,
            # Fenêtre prescrite et pas entre deux prises : l'écran les affiche
            # pour que le médecin reconnaisse SA prescription.
            'duree_jours': max(1, self.duree_jours or 1),
            'intervalle': max(1, self.intervalle_jours or 1),
            'statut': statut,
            'libelle': libelle,
            'date_debut': self.date_debut(),
            'date_fin': self.date_fin(),
        }

class AdministrationMedicament(TimespantedModel):
    """Occurrence attendue d'une ligne de traitement pour une date + un moment.

    Identifiable individuellement par :
    patient / prescription / ligne / date / moment / ordre.
    """
    ligne = models.ForeignKey(PrescriptionLigne, on_delete=models.CASCADE,
                              related_name='administrations', verbose_name="Ligne")
    date = models.DateField(verbose_name="Date d'administration")
    moment = models.CharField(max_length=10, choices=MOMENTS_ADMINISTRATION, verbose_name="Moment")
    ordre = models.PositiveSmallIntegerField(default=1, verbose_name="Ordre")
    # RATTRAPAGE : acte posé un jour où le plan ne prévoyait RIEN — le plus
    # souvent après la fin de la prescription (« le traitement était terminé, on
    # l'a quand même administré »), parfois sur un jour creux d'un traitement à
    # intervalle.
    #
    # La marque sert à ne jamais confondre ce qui avait été PRESCRIT avec ce qui
    # a été FAIT en plus : les compteurs d'avancement ne parcourent que les jours
    # dus, donc un rattrapage ne fait jamais dépasser 100 %. Sans elle, la seule
    # façon de le savoir serait de recalculer `jours_dus()` ligne par ligne.
    rattrapage = models.BooleanField(
        default=False, verbose_name="Rattrapage",
        help_text="Acte enregistré hors du planning prévu par la prescription.")

    class Meta:
        verbose_name = "Administration de médicament"
        verbose_name_plural = "Administrations de médicament"
        ordering = ['date', 'moment', 'ordre', 'id']
        constraints = [
            # `ordre` a été RETIRÉ de la clé : tant qu'il y figurait, une
            # occurrence en double passait en changeant simplement d'ordre
            # (ligne, date, MATIN, ordre=2). Toute écriture du projet utilise
            # ordre=1, donc la seule occurrence réelle est (ligne, date, moment).
            models.UniqueConstraint(fields=['ligne', 'date', 'moment'], name='uniq_admin_ligne_date_moment')
        ]
        indexes = [
            models.Index(fields=['ligne', 'date']),
        ]

    def __str__(self):
        return f"Admin #{self.id} {self.date} {self.get_moment_display()}"

    @property
    def patient(self):
        l = self.ligne
        if l and l.prescription and l.prescription.consultation:
            return l.prescription.consultation.patient
        return None

    @property
    def prescription(self):
        return self.ligne.prescription if self.ligne else None

    @property
    def statut_courant(self):
        """Statut effectif (dernier événement) — en attente si aucun."""
        dernier = self.suivi.order_by('-date_heure', '-id').first()
        return dernier.statut if dernier else 'EN_ATTENTE'

    def echeance(self):
        """Instant limite de cette occurrence (None si moment inconnu)."""
        return echeance_moment(self.moment, self.date)

    def est_depassee(self, maintenant=None):
        """L'échéance de cette occurrence est-elle passée ?

        Sert à deux choses, et c'est la MÊME règle pour les deux : déclarer
        automatiquement « non effectuée » une occurrence que personne n'a
        servie, et marquer HORS DÉLAI un acte enregistré trop tard.
        """
        limite = self.echeance()
        if limite is None:
            return False
        return (maintenant or timezone.now()) >= limite


class SuiviAdministration(TimespantedModel):
    """Événement de suivi d'une administration (IMMUABLE).

    Chaque intervention d'une infirmière ajoute un événement ; l'historique
    n'est jamais écrasé (cas de relève : infirmière A puis infirmière B).
    """
    STATUTS = (
        ('EFFECTUE', 'Effectué'),
        ('NON_EFFECTUE', 'Non effectué'),
    )
    administration = models.ForeignKey(AdministrationMedicament, on_delete=models.CASCADE,
                                       related_name='suivi', verbose_name="Administration")
    infirmiere = models.ForeignKey('parametrage.CustomUser', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='suivi_administrations', verbose_name="Infirmière")
    date_heure = models.DateTimeField(default=timezone.now, verbose_name="Date / heure")
    statut = models.CharField(max_length=12, choices=STATUTS, verbose_name="Statut")
    motif = models.TextField(blank=True, null=True, verbose_name="Motif (si non effectué)")
    observation = models.TextField(blank=True, null=True, verbose_name="Observation")
    observation_fiche = models.ForeignKey('RapportSurveillanceInfirmiere', on_delete=models.SET_NULL,
                                          null=True, blank=True, related_name='suivi_administrations',
                                          verbose_name="Fiche de surveillance (observation)")
    # L'acte s'est-il produit APRÈS l'échéance de son moment ?
    #
    # Sans ce marqueur, une dose du matin administrée à 14 h était
    # indistinguable d'une dose donnée à 8 h : les deux portaient « EFFECTUE »,
    # et seul `date_heure` — l'instant de SAISIE — les séparait. Or c'est
    # précisément ce que la règle demande de conserver : l'administration
    # tardive doit RESTER IDENTIFIABLE comme effectuée après échéance, sans que
    # son historique soit ni supprimé ni modifié.
    #
    # Vrai aussi sur l'événement automatique « Date dépassée », qui constate
    # l'absence d'acte à l'échéance.
    hors_delai = models.BooleanField(
        default=False, verbose_name="Hors délai",
        help_text="L'échéance du moment était déjà passée : soit l'infirmière a "
                  "administré en retard, soit l'occurrence a été automatiquement "
                  "déclarée non effectuée faute d'acte.")

    class Meta:
        verbose_name = "Suivi d'administration"
        verbose_name_plural = "Suivis d'administration"
        ordering = ['-date_heure', '-id']
        constraints = [
            # AU PLUS UN « effectué » par occurrence — la garantie qui manquait :
            # l'interface masquait les boutons, mais deux clics simultanés ou un
            # appel direct à l'API empilaient plusieurs EFFECTUE sur le même
            # moment. Index PARTIEL (condition) : les NON_EFFECTUE restent libres,
            # la relève doit pouvoir reprendre un soin déclaré non fait.
            models.UniqueConstraint(
                fields=['administration'], condition=models.Q(statut='EFFECTUE'),
                name='uniq_suivi_effectue_par_administration'),
        ]
        indexes = [
            models.Index(fields=['administration']),
            models.Index(fields=['infirmiere']),
        ]

    def __str__(self):
        return f"Suivi #{self.id} - {self.get_statut_display()} ({self.administration_id})"

class RapportSurveillanceInfirmiere(TimespantedModel):
    """Observation / surveillance infirmière liée à une prescription (DAR)."""
    prescription = models.ForeignKey(PrescriptionMedicale, on_delete=models.CASCADE,
                                     null=True, blank=True, related_name='surveillances',
                                     verbose_name="Prescription médicale")
    consultation = models.ForeignKey(Consultation, on_delete=models.SET_NULL, null=True, blank=True,
                                     verbose_name="Consultation")
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL, null=True, blank=True,
                                verbose_name="Patient")
    infirmiere = models.ForeignKey('parametrage.CustomUser', on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name='rapports_infirmier',
                                   verbose_name="Infirmière")
    date = models.DateTimeField(default=timezone.now, verbose_name="Date / heure")
    # Clé « journée » de la fiche. `date` est un datetime : deux fiches du même
    # jour à deux heures différentes ne sont pas détectables comme doublons avec
    # lui seul. Alimenté automatiquement par save(), jamais saisi à la main.
    jour = models.DateField(null=True, blank=True, verbose_name="Jour concerné")
    moment = models.CharField(max_length=10, choices=MOMENTS_ADMINISTRATION, blank=True, null=True,
                              verbose_name="Moment (MATIN / MIDI / SOIR)")
    donnees = models.TextField(blank=True, null=True, verbose_name="D — Données / informations / risque")
    actions = models.TextField(blank=True, null=True, verbose_name="A — Actions")
    resultats = models.TextField(blank=True, null=True, verbose_name="R — Résultats")

    class Meta:
        verbose_name = "Rapport de surveillance infirmière"
        verbose_name_plural = "Rapports de surveillance infirmière"
        ordering = ['-date', '-id']
        # PLUS DE CONTRAINTE « UNE SEULE FICHE PAR (prescription, jour, moment) ».
        #
        # Elle traitait la PRESCRIPTION comme une unité d'administration unique —
        # exactement la confusion que la tâche 51 corrige. Un médecin qui AJOUTE
        # une ligne à une prescription dont le Matin est déjà administré rendait
        # le moment entier impossible à consigner : la nouvelle ligne n'avait
        # plus aucun moyen d'être suivie depuis le formulaire d'observation,
        # alors qu'elle n'avait, elle, jamais reçu la moindre administration.
        #
        # La protection contre les VRAIS doublons reste entière, et à son bon
        # niveau — celui de la LIGNE :
        #   * `AdministrationMedicament` : `uniq_admin_ligne_date_moment` ;
        #   * `SuiviAdministration` : une seule EFFECTUE par occurrence.
        #
        # Le refus d'une fiche REDONDANTE (tout est déjà administré) est
        # désormais prononcé par la VUE, qui sait le distinguer d'une fiche
        # apportant des données nouvelles.
        constraints = []
        indexes = [
            models.Index(fields=['infirmiere']),
            models.Index(fields=['prescription']),
            models.Index(fields=['prescription', 'date', 'moment']),
        ]

    def save(self, *args, **kwargs):
        # `jour` est DÉRIVÉ de `date` : jamais saisi, donc jamais incohérent avec
        # lui. On ne l'écrase pas s'il est déjà posé (relecture d'une fiche
        # historique dont la date aurait été ajustée).
        if self.date and not self.jour:
            self.jour = (timezone.localtime(self.date) if timezone.is_aware(self.date)
                         else self.date).date()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Rapport infirmier {self.id} — {self.patient.nom if self.patient else '-'}"

class TraitementInfirmier(TimespantedModel):
    """Soin / traitement affecté à une infirmière (patients ambulatoires).

    Créé automatiquement quand une consultation est créée avec une infirmière
    affectée. Les informations patient / service / infirmière sont récupérées
    via la relation Consultation (pas de duplication inutile).
    """
    STATUTS = (
        ('A_FAIRE', 'À faire'),
        ('EN_COURS', 'En cours'),
        ('TERMINE', 'Terminé'),
        ('ANNULE', 'Annulé'),
    )
    consultation = models.ForeignKey(Consultation, on_delete=models.CASCADE,
                                     related_name='traitements_infirmiers', verbose_name="Consultation")
    infirmiere = models.ForeignKey('parametrage.CustomUser', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='traitements_infirmiers', verbose_name="Infirmière")
    traitement = models.TextField(blank=True, null=True, verbose_name="Traitement / soin affecté")
    type_traitement = models.ForeignKey(
        'TypeTraitement', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='traitements_infirmiers', verbose_name="Type de traitement")
    statut = models.CharField(max_length=10, choices=STATUTS, default='A_FAIRE', verbose_name="Statut")
    date_prise_en_charge = models.DateTimeField(blank=True, null=True, verbose_name="Prise en charge")
    date_finalisation = models.DateTimeField(blank=True, null=True, verbose_name="Finalisation")

    class Meta:
        verbose_name = "Traitement infirmier"
        verbose_name_plural = "Traitements infirmiers"
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['infirmiere', 'statut']),
            models.Index(fields=['consultation']),
        ]

    def __str__(self):
        return f"Traitement #{self.id} - {self.consultation.patient.nom if self.consultation and self.consultation.patient else '-'}"

class OrdonnanceSoins(TimespantedModel):
    """Ordonnance de soins établie par un infirmier (circuit A, sans médecin)."""
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL, null=True, blank=True)
    passage = models.ForeignKey('Passage', on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='ordonnances_soins')
    consultation = models.ForeignKey('Consultation', on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='ordonnances_soins')
    traitement_infirmier = models.ForeignKey(
        'TraitementInfirmier', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='ordonnances_soins', verbose_name="Prise en charge infirmière")
    infirmiere = models.ForeignKey('parametrage.CustomUser', on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name='ordonnances_soins')
    date_prescription = models.DateTimeField(default=timezone.now)
    observation = models.TextField(blank=True, null=True, verbose_name="Observation / consigne")
    statut = models.CharField(max_length=12, choices=(('ACTIVE', 'Active'), ('ANNULEE', 'Annulée')),
                              default='ACTIVE')

    class Meta:
        verbose_name = "Ordonnance de soins infirmiers"
        verbose_name_plural = "Ordonnances de soins infirmiers"
        ordering = ['-date_prescription', '-id']

    def __str__(self):
        return 'Ordonnance de soins #%s — %s' % (
            self.pk, self.patient.nom if self.patient else '—')


class OrdonnanceSoinLigne(TimespantedModel):
    ordonnance = models.ForeignKey(OrdonnanceSoins, on_delete=models.CASCADE,
                                   related_name='lignes')
    produit = models.ForeignKey('gestionstock.Farticle', on_delete=models.SET_NULL,
                                null=True, blank=True, related_name='lignes_ordonnances_soins')
    designation = models.CharField(max_length=255, verbose_name="Produit / médicament")
    quantite = models.CharField(max_length=100, blank=True, null=True, verbose_name="Quantité")
    posologie = models.CharField(max_length=255, blank=True, null=True, verbose_name="Posologie / consigne")

    class Meta:
        verbose_name = "Ligne d'ordonnance de soins"
        verbose_name_plural = "Lignes d'ordonnances de soins"
        ordering = ['id']


class ActeMedical(TimespantedModel):
    """Nomenclature configurable des actes médicaux et infirmiers."""
    MODES_FACTURATION = (
        ('SEPAREE', 'Facturé séparément'),
        ('INCLUSE', 'Inclus dans le type de traitement'),
        ('NON_FACTURE', 'Non facturable'),
    )
    code = models.CharField(max_length=50, verbose_name="Code")
    libelle = models.CharField(max_length=180, verbose_name="Libellé de l'acte")
    description = models.TextField(blank=True, null=True, verbose_name="Description")
    categorie = models.CharField(max_length=100, blank=True, null=True, verbose_name="Catégorie")
    actif = models.BooleanField(default=True, verbose_name="Actif")
    montant_usd = models.FloatField(default=0, verbose_name="Tarif USD")
    montant_cdf = models.FloatField(default=0, verbose_name="Tarif CDF")
    mode_facturation = models.CharField(
        max_length=20, choices=MODES_FACTURATION, default='SEPAREE',
        verbose_name="Mode de facturation")
    type_traitement = models.ForeignKey(
        'TypeTraitement', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='actes_medicaux', verbose_name="Type de traitement associé")

    class Meta:
        verbose_name = "Acte médical"
        verbose_name_plural = "Actes médicaux"
        ordering = ['libelle', 'code']
        constraints = [
            models.UniqueConstraint(Lower('code'), name='actemedical_code_unique'),
        ]
        indexes = [models.Index(fields=['sirccussal', 'actif'])]

    def __str__(self):
        return '%s — %s' % (self.code, self.libelle)


class ObservationActe(TimespantedModel):
    """Relation plusieurs-à-plusieurs entre une observation et les actes réalisés."""
    observation = models.ForeignKey(
        'ObservationInfirmiere', on_delete=models.CASCADE,
        related_name='actes_realises', verbose_name="Observation infirmière")
    prescription = models.ForeignKey(
        'PrescriptionMedicale', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='actes_realises', verbose_name="Prescription médicale (globale)")
    acte = models.ForeignKey(
        ActeMedical, on_delete=models.PROTECT,
        related_name='observations', verbose_name="Acte médical")
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL, null=True, blank=True)
    passage = models.ForeignKey('Passage', on_delete=models.SET_NULL, null=True, blank=True)
    consultation = models.ForeignKey('Consultation', on_delete=models.SET_NULL, null=True, blank=True)
    traitement_infirmier = models.ForeignKey(
        'TraitementInfirmier', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='actes_realises')
    professionnel = models.ForeignKey(
        'parametrage.CustomUser', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='actes_realises')
    date_heure = models.DateTimeField(default=timezone.now, verbose_name="Date et heure")
    statut = models.CharField(
        max_length=12, choices=(('REALISE', 'Réalisé'), ('ANNULE', 'Annulé')),
        default='REALISE', verbose_name="Statut de réalisation")
    tarif_usd = models.FloatField(default=0, verbose_name="Tarif USD appliqué")
    tarif_cdf = models.FloatField(default=0, verbose_name="Tarif CDF appliqué")

    class Meta:
        verbose_name = "Acte réalisé sur observation"
        verbose_name_plural = "Actes réalisés sur observations"
        ordering = ['date_heure', 'id']
        constraints = [
            models.UniqueConstraint(fields=['observation', 'acte'],
                                    name='observation_acte_unique'),
        ]
        indexes = [models.Index(fields=['patient', 'consultation'])]

    def __str__(self):
        return '%s — %s' % (self.observation_id, self.acte.libelle)


class ObservationInfirmiere(TimespantedModel):
    """Intervention réellement effectuée par l'infirmière pour un TraitementInfirmier."""
    RESULTATS = (
        ('REALISE', 'Réalisé'),
        ('PARTIEL', 'Partiel'),
        ('REFUSE', 'Refusé'),
    )
    traitement = models.ForeignKey(TraitementInfirmier, on_delete=models.CASCADE,
                                   related_name='observations', verbose_name="Traitement infirmier")
    infirmiere = models.ForeignKey('parametrage.CustomUser', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='observations_infirmieres', verbose_name="Infirmière")
    soin_effectue = models.TextField(blank=True, null=True, verbose_name="Soin effectué")
    dose = models.CharField(max_length=100, blank=True, null=True, verbose_name="Dose")
    observation = models.TextField(blank=True, null=True, verbose_name="Observation")
    remarque = models.TextField(blank=True, null=True, verbose_name="Remarque")
    date_soin = models.DateTimeField(default=timezone.now, verbose_name="Date et heure du soin")
    resultat = models.CharField(max_length=10, choices=RESULTATS, blank=True, null=True, verbose_name="Résultat")
    actes = models.ManyToManyField(
        'ActeMedical', through='ObservationActe', related_name='observations_infirmieres',
        blank=True, verbose_name="Actes médicaux réalisés")

    class Meta:
        verbose_name = "Observation infirmière"
        verbose_name_plural = "Observations infirmières"
        ordering = ['-date_soin', '-id']
        indexes = [
            models.Index(fields=['traitement']),
            models.Index(fields=['infirmiere']),
        ]

    def __str__(self):
        return f"Observation #{self.id} - {self.soin_effectue or ''} ({self.date_soin.strftime('%d/%m/%Y %H:%M') if self.date_soin else '-'})"

class Diagnostique(TimespantedModel):
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL, null=True, blank=True)
    diagnostique = models.TextField(blank=True, null=True, verbose_name="Diagnostic")
    consultation = models.ForeignKey(Consultation, on_delete=models.SET_NULL, null=True, blank=True)
    decision = models.ForeignKey(
        DecisionConsultation, on_delete=models.SET_NULL,
        null=True, blank=True, verbose_name="Décision",
        related_name='diagnostiques')

    class Meta:
        verbose_name = "Diagnostic"
        verbose_name_plural = "Diagnostics"
        indexes = [
            models.Index(fields=['sirccussal', 'patient']),
            models.Index(fields=['sirccussal', 'consultation']),
        ]

    def __str__(self):
        return f"Diagnostic {self.patient.nom if self.patient else 'N/A'} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"

    @property
    def decision_code(self):
        """Code stable de la décision (compatibilité avec l'ancienne logique texte)."""
        return self.decision.code if self.decision else ''

statuts = (
        ('ordinaire', 'Ordinaire'),
        ('special', 'Spécial'),
     )

# Famille d'un examen paraclinique : c'est ce que le médecin choisit en premier,
# avant de désigner l'examen lui-même.
FAMILLES_EXAMEN = (
    ('LABORATOIRE', 'Laboratoire'),
    ('IMAGERIE', 'Imagerie'),
)

# Cycle de vie d'une DEMANDE d'examen. Le statut vit sur la demande, pas sur
# l'examen du catalogue : c'est la prescription d'un patient qui avance.
STATUTS_DEMANDE_EXAMEN = (
    ('DEMANDE', 'Demandé'),
    ('EN_COURS', 'En cours'),
    ('REALISE', 'Réalisé'),
)

# ÉTAT DE VALIDATION — INDÉPENDANT DU STATUT DE RÉALISATION.
#
# `statut` dit où en est l'examen (demandé, en cours, réalisé). Ce second
# registre dit si le résultat produit a été soumis, validé ou retourné. Les
# deux ne doivent jamais être confondus : un examen REALISE peut attendre son
# validateur, et un résultat REFUSE reste REALISE tant qu'il n'a pas été
# corrigé et re-soumis.
STATUTS_VALIDATION_EXAMEN = (
    ('BROUILLON', 'Brouillon'),
    ('SOUMIS', 'Soumis à validation'),
    ('VALIDE', 'Validé'),
    ('REFUSE', 'Retourné pour correction'),
)

ACTIONS_VALIDATION_EXAMEN = (
    ('SAISIE', 'Saisie du résultat'),
    ('SOUMISSION', 'Soumission à validation'),
    ('VALIDATION', 'Validation du résultat'),
    ('REFUS', 'Retour pour correction'),
    ('CORRECTION', 'Correction du résultat'),
)

# MOTIFS DE NON-RÉALISATION (tâche 107, §1.C et §2.C).
#
# Un examen prescrit n'est pas toujours réalisable : prélèvement impossible,
# échantillon non conforme, réactif manquant. Jusqu'ici le laboratoire n'avait
# que deux issues — écrire un résultat, ou laisser la ligne en attente pour
# toujours. La conséquence était double, et également mauvaise : soit on
# inventait une valeur pour sortir la ligne de la file, soit on ne validait
# jamais le rapport.
#
# UNE LISTE FERMÉE, ET NON UN TEXTE LIBRE. C'est elle qui rend le « statut
# explicite » VÉRIFIABLE : le backend doit pouvoir décider qu'une ligne est
# documentée sans interpréter une phrase. « AUTRE » garde la porte ouverte, et
# c'est `precision_non_realise` qui porte alors le détail.
#
# Ces lignes ne sont PAS des résultats : un examen ainsi marqué est COMPLET au
# sens de la validation (§2.C), mais il n'est jamais présenté comme un résultat
# biologique (§3.B) — le rapport affiche le motif à la place de la valeur.
MOTIFS_NON_REALISE = (
    ('PRELEVEMENT_IMPOSSIBLE', 'Prélèvement impossible'),
    ('ECHANTILLON_NON_CONFORME', 'Échantillon non conforme'),
    ('EXAMEN_INDISPONIBLE', 'Examen indisponible au laboratoire'),
    ('PATIENT_ABSENT', 'Patient absent / non venu'),
    ('ERREUR_PREANALYTIQUE', 'Erreur pré-analytique'),
    ('EXAMEN_ANNULE', 'Examen annulé par le prescripteur'),
    ('AUTRE', 'Autre (préciser)'),
)

# Un code de motif est VALIDE s'il figure dans la liste ci-dessus. Source unique
# de la règle : la vue d'écriture du laboratoire et la validation du rapport
# l'appellent, au lieu d'en écrire chacune une copie qui finirait par diverger.
MOTIFS_NON_REALISE_CODES = frozenset(code for code, _ in MOTIFS_NON_REALISE)

class historique_diag(TimespantedModel):
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL, null=True, blank=True)
    diagnostique = models.TextField(blank=True, null=True, verbose_name="Diagnostic")
    consultation = models.ForeignKey(Consultation, on_delete=models.SET_NULL, null=True, blank=True)
    past_decision = models.TextField(blank=True, null=True, verbose_name="Decision", max_length=20)
    actuel_decision = models.TextField(blank=True, null=True, verbose_name="Decision", max_length=20)
    # ÉTAPE qui a provoqué le changement. Sans elle, l'historique disait QUOI a
    # changé mais pas POURQUOI ni d'où : impossible de rattacher une décision à
    # l'étape qui l'a produite. Nullable — les entrées antérieures n'en ont pas,
    # et le formulaire de conclusion écrit sans étape source identifiée.
    etape = models.ForeignKey('ConsultationEtape', on_delete=models.SET_NULL, null=True,
                              blank=True, related_name='+', verbose_name="Étape d'origine")

    class Meta:
        verbose_name = "Historique_diag"
        verbose_name_plural = "Historique_diags"
        indexes = [
            models.Index(fields=['sirccussal', 'patient']),
            models.Index(fields=['sirccussal', 'consultation']),
            models.Index(fields=['consultation', 'created_at']),
        ]
    
    def __str__(self):
        return f"Diagnostic historique {self.patient.nom if self.patient else 'N/A'} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"
    


class CategorieTypeExamen(TimespantedModel):
    """CATÉGORIE D'UN TYPE D'EXAMEN (tâche 108, §1) — un quatrième classement.

    POURQUOI UN MODÈLE DE PLUS, ET NON `CategorieExamen`.
    `CategorieExamen` existe déjà, mais elle classe les EXAMENS **SOUS** un type
    (famille -> type -> catégorie : « Thorax » sous « Radiologie »). Le besoin de
    la tâche 108 est l'INVERSE : une catégorie qui range les TYPES eux-mêmes —
    le rapport de référence écrit « Catégorie du type d'examen : A », puis
    « Type d'examen : Hématologie — NFS ». Réutiliser `CategorieExamen` aurait
    imposé de lui retirer sa relation au type, donc de casser la classification
    déjà en service ; la tâche demande explicitement de ne pas dupliquer les
    catégories existantes, et c'est bien deux notions distinctes.

    LE NOM PORTE « TYPE » : sans lui, trois « catégories » coexisteraient dans le
    projet — celle-ci, `CategorieExamen`, et la catégorie du PATIENT
    (`CategorieMalade`) — et le rapport devrait les distinguer par des phrases.
    Deux d'entre elles apparaissent d'ailleurs sur le MÊME document (§3), où
    l'ambiguïté serait immédiate.

    Rattachée à la SOCIÉTÉ comme le reste du référentiel (`sirccussal`), et
    portant sa FAMILLE : un type d'imagerie ne doit pas se voir proposer une
    catégorie de laboratoire.
    """
    designation = models.CharField(max_length=100, verbose_name="Libellé")
    famille = models.CharField(max_length=15, choices=FAMILLES_EXAMEN,
                               blank=True, null=True, default='LABORATOIRE',
                               verbose_name="Famille (Laboratoire / Imagerie)")
    actif = models.BooleanField(default=True, verbose_name="Actif")
    ordre = models.PositiveIntegerField(default=0, verbose_name="Ordre")

    class Meta:
        verbose_name = "Catégorie de type d'examen"
        verbose_name_plural = "Catégories de type d'examen"
        ordering = ['ordre', 'designation', 'id']
        indexes = [
            models.Index(fields=['sirccussal', 'famille', 'actif']),
        ]

    def __str__(self):
        return self.designation or "Catégorie de type"


class CategorieDemande(TimespantedModel):
    """CATÉGORIE GLOBALE D'UNE DEMANDE DE LABORATOIRE (tâche 111).

    ELLE CLASSE LA DEMANDE, PAS SES LIGNES. Le médecin la choisit UNE FOIS, à la
    création, et elle vaut pour toute la demande — tous ses types, tous ses
    examens individuels, sous un même `code`.

    CE N'EST NI `CategorieTypeExamen`, NI `CategorieExamen`, NI `CategorieMalade`,
    et la tâche 111 l'écrit noir sur blanc : « Conserver les catégories déjà
    associées aux types d'examens dans le catalogue. Ne pas les supprimer, les
    remplacer ou les confondre avec la nouvelle catégorie globale. » Trois
    sujets distincts, donc trois modèles : la catégorie du TYPE range les types
    entre eux, celle de l'EXAMEN range les examens sous un type, celle du
    PATIENT est administrative — et celle-ci range les DEMANDES.

    Rattachée à la SOCIÉTÉ comme le reste du référentiel (`sirccussal`) et
    portant sa FAMILLE : une demande d'imagerie ne doit pas se voir proposer une
    catégorie de laboratoire.
    """
    designation = models.CharField(max_length=100, verbose_name="Libellé")
    famille = models.CharField(max_length=15, choices=FAMILLES_EXAMEN,
                               blank=True, null=True, default='LABORATOIRE',
                               verbose_name="Famille (Laboratoire / Imagerie)")
    actif = models.BooleanField(default=True, verbose_name="Actif")
    ordre = models.PositiveIntegerField(default=0, verbose_name="Ordre")

    class Meta:
        verbose_name = "Catégorie de demande"
        verbose_name_plural = "Catégories de demande"
        ordering = ['ordre', 'designation', 'id']
        indexes = [
            models.Index(fields=['sirccussal', 'famille', 'actif']),
        ]

    def __str__(self):
        return self.designation or "Catégorie de demande"


class TypeExamen(TimespantedModel):
    designation = models.CharField(max_length=50, blank=True, null=True, verbose_name="Désignation")
    # Un examen de laboratoire et un examen d'imagerie ne se prescrivent pas de
    # la même façon : le médecin choisit d'abord la famille, qui filtre ensuite
    # la liste des examens. Classer la CATÉGORIE (et non chaque examen) évite de
    # ressaisir l'information à chaque ajout au catalogue.
    famille = models.CharField(max_length=15, choices=FAMILLES_EXAMEN, blank=True, null=True,
                               default='LABORATOIRE', verbose_name="Famille (Laboratoire / Imagerie)")
    # PRIX DU TYPE (tâche 107, §2.A) — LA TARIFICATION DU LABORATOIRE CHANGE DE
    # PORTEUR : le médecin ne paie plus la SOMME des examens individuels d'un
    # bilan, mais le prix du BILAN lui-même. « Hématologie — NFS » a un tarif,
    # et les six lignes qu'il contient n'en ont pas chacune un.
    #
    # NULLABLE, et c'est la clé de la compatibilité : les types déjà enregistrés
    # n'ont pas de prix, et les fonctionnalités existantes — dont toute
    # l'Imagerie — continuent de lire `Examens.prix`, qui n'est ni retiré ni
    # renommé (§2.A, dernière puce). Aucune donnée n'est reprise ni inventée.
    prix = models.FloatField(null=True, blank=True, verbose_name="Prix du type")
    # CATÉGORIE DU TYPE (tâche 108, §1). NULLABLE, comme tout ce qui est ajouté
    # après coup : les types déjà enregistrés n'en ont pas, la classification se
    # fera progressivement, et AUCUNE donnée n'est reprise ni inventée. C'est la
    # règle de compatibilité du projet, et §1 la rappelle : « Être conservée avec
    # les demandes historiques selon les règles de compatibilité du projet ».
    categorie_type = models.ForeignKey('CategorieTypeExamen', on_delete=models.SET_NULL,
                                       null=True, blank=True, related_name='types',
                                       verbose_name="Catégorie du type d'examen")

    class Meta:
        db_table = 'TypeExamen'
        verbose_name = "Type d'Examen"
        verbose_name_plural = "Types d'Examens"
        indexes = [
            models.Index(fields=['sirccussal', 'designation']),
            models.Index(fields=['sirccussal', 'famille']),
        ]
    
    def __str__(self):
        return f"{self.designation} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"
         
class CategorieExamen(TimespantedModel):
    """Sous-catégorie d'un examen paraclinique (tâche 75) — TROISIÈME niveau.

    La hiérarchie est désormais : FAMILLE (Laboratoire / Imagerie, portée par
    `TypeExamen.famille`) -> TYPE (`TypeExamen`, ex. « Imagerie », « Radiologie »)
    -> CATÉGORIE (ce modèle, ex. « Thorax », « Abdominal »).

    CE NIVEAU EST AJOUTÉ, PAS SUBSTITUÉ : dans une même famille on distingue
    plusieurs types, et un type peut lui-même se subdiviser. Les examens déjà
    classés par leur seul `type` restent parfaitement valides — la catégorie est
    FACULTATIVE (`Examens.categorie`, nullable), et aucune donnée existante n'est
    touchée.

    Rattachée à la SOCIÉTÉ comme le reste du référentiel (`sirccussal`), donc
    cloisonnée par `filtrer_par_societe` : chaque société gère ses propres
    sous-catégories depuis l'admin.
    """
    designation = models.CharField(max_length=100, verbose_name="Libellé")
    # Le TYPE de rattachement. Nullable : une sous-catégorie peut exister avant
    # que son type ne soit décidé, et les lignes créées sans type ne doivent pas
    # bloquer l'enregistrement.
    type = models.ForeignKey(TypeExamen, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='categories', verbose_name="Type d'examen")
    ordre = models.PositiveIntegerField(default=0, verbose_name="Ordre")
    actif = models.BooleanField(default=True, verbose_name="Actif")
    inclure_rapports = models.BooleanField(
        default=True,
        verbose_name="Inclure dans les rapports",
        help_text="Catégorie prise en compte dans les rapports mensuels et statistiques.")

    class Meta:
        verbose_name = "Catégorie d'examen"
        verbose_name_plural = "Catégories d'examen"
        ordering = ['ordre', 'designation', 'id']
        indexes = [
            models.Index(fields=['sirccussal', 'actif']),
            models.Index(fields=['type', 'actif']),
        ]

    def __str__(self):
        return self.designation or "Catégorie"


def normaliser_code_examen(code):
    """CODE D'EXAMEN NORMALISÉ (tâche 148, §2).

    La comparaison d'unicité doit ignorer les espaces — y compris INTERNES — et
    la casse : « ex001 », « EX 001 » et « EX001 » désignent le même code pour un
    utilisateur, et deux examens ne doivent pas pouvoir les porter séparément.
    """
    return ''.join(str(code or '').split()).upper()


def generer_code_examen():
    """PROCHAIN CODE LIBRE, au format historique `EX001`, `EX002`…

    Le format est celui que le catalogue utilise déjà (codes EX001 à EX010 en
    base) : lisible, trié naturellement, et sans collision avec un code saisi
    manuellement. On repart du plus grand numéro existant, puis on avance tant
    que le code est pris — y compris par un code non numérique de la même
    forme. La contrainte d'unicité en base reste le garde-fou final en cas de
    créations simultanées.
    """
    maxi = 0
    for code in Examens.objects.values_list('code', flat=True):
        code = normaliser_code_examen(code)
        if code.startswith('EX') and code[2:].isdigit():
            maxi = max(maxi, int(code[2:]))
    suivant = maxi + 1
    while Examens.objects.filter(code='EX%03d' % suivant).exists():
        suivant += 1
    return 'EX%03d' % suivant


class Examens(TimespantedModel):
    # CODE EXAMEN (tâche 148, §2) — UNIQUE EN BASE, ET GÉNÉRÉ AUTOMATIQUEMENT.
    #
    # Il était auparavant un champ libre sans contrainte, alimenté par un
    # compteur côté vue : deux enregistrements pouvaient porter le même code.
    # La contrainte `unique=True` protège désormais l'intégrité même en cas de
    # créations simultanées, et `save()` ci-dessous complète un code vide au
    # lieu de refuser une création venant d'une API qui ne le fournit pas.
    code = models.CharField(max_length=20, unique=True, blank=True,
                            verbose_name="Code examen")
    examen = models.CharField(max_length=50, blank=True, null=True, verbose_name="Nom de l'examen")
    # FAMILLE PORTÉE PAR L'EXAMEN (tâche 75_ajustement, option A).
    #
    # Jusqu'ici la famille n'existait QUE par la catégorie (`type.famille`) : un
    # examen sans type n'avait donc aucune famille, ne pouvait être filtré, et
    # `examens_catalogue` allait jusqu'à le rendre INVISIBLE au médecin. Or le
    # médecin doit pouvoir créer « NFS » ou « Radiographie thorax » en ne donnant
    # que la FAMILLE et le NOM — le responsable classant ensuite.
    #
    # NULLABLE, et c'est la clé de la compatibilité : les examens déjà
    # enregistrés n'ont pas de famille propre. Leur famille effective reste lue
    # sur leur type (voir `_filtre_famille_examen`), donc rien ne disparaît.
    famille = models.CharField(max_length=15, choices=FAMILLES_EXAMEN, blank=True, null=True,
                               verbose_name="Famille (Laboratoire / Imagerie)")
    type = models.ForeignKey(TypeExamen, on_delete=models.SET_NULL, null=True, blank=True)
    # SOUS-CATÉGORIE (tâche 75). FACULTATIVE par construction : `SET_NULL` et
    # `null=True`. Imposer une catégorie aux examens déjà enregistrés les
    # obligerait à une reprise de données arbitraire — la classification se fera
    # progressivement, ou pas du tout.
    categorie = models.ForeignKey(CategorieExamen, on_delete=models.SET_NULL,
                                  null=True, blank=True, related_name='examens',
                                  verbose_name="Catégorie d'examen")
    statut = models.CharField(max_length=10, blank=True, null=True, choices=statuts, default="ordinaire")
    prix = models.FloatField(db_column='PRIX', blank=True, null=True)
    # DEVISE DU TARIF : USD ou FC, au même niveau que le prix qu'elle qualifie.
    devise = models.CharField(max_length=3, choices=devise, default='USD',
                              blank=True, null=True, verbose_name="Devise")
    comment = models.CharField(max_length=100, blank=True, null=True, verbose_name="Commentaire")
    val_normal = models.CharField(max_length=50, blank=True, null=True, verbose_name="Valeur normale")
    
    class Meta:
        verbose_name = "Examen"
        verbose_name_plural = "Examens"
        indexes = [
            models.Index(fields=['sirccussal', 'examen']),
            models.Index(fields=['sirccussal', 'type']),
            models.Index(fields=['sirccussal', 'statut']),
        ]
    
    def save(self, *args, **kwargs):
        """Normalise le code, et le génère s'il est vide.

        TOUS LES CHEMINS D'ÉCRITURE passent par ici — formulaire du catalogue,
        création à la volée depuis une consultation, administration Django,
        code applicatif. Une API qui n'envoie pas de code reçoit donc un code
        unique au lieu d'une ligne sans code.
        """
        self.code = normaliser_code_examen(self.code)[:20]
        if not self.code:
            self.code = generer_code_examen()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.examen} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"

# ÉTABLISSEMENT D'UNE DEMANDE D'EXAMEN (tâche 105, §2) : l'examen est-il
# demandé À L'INTÉRIEUR du centre (« Interne ») ou confié à un prestataire
# extérieur (« Externe ») ? C'est une information COMPLÉMENTAIRE : elle ne
# change ni la famille de l'examen, ni son type, ni son destinataire, ni son
# circuit. Le laboratoire et l'imagerie continuent de traiter la demande comme
# avant — seul le dossier du patient s'enrichit.
#
# DEUX VALEURS, ET RIEN D'AUTRE. Le contrôle vit dans les vues d'écriture : une
# valeur absente ou inconnue retombe sur INTERNE, qui est le cas courant.
ETABLISSEMENTS_EXAMEN = (
    ('INTERNE', 'Interne'),
    ('EXTERNE', 'Externe'),
)


class ExamEffectuez(TimespantedModel):
    code = models.CharField(max_length=50, null=True, blank=True)
    # AUTORISATION FINANCIÈRE : False tant que la prestation soumise à paiement
    # préalable n'a pas été réglée ; True pour les exemptions / après paiement.
    financier_autorise = models.BooleanField(default=True,
                                              verbose_name="Autorisé financièrement")
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL, null=True, blank=True)
    examen = models.ForeignKey(Examens, on_delete=models.SET_NULL, null=True, blank=True)
    comment = models.CharField(max_length=100, blank=True, null=True, verbose_name="Commentaire")
    # BUT DE L'EXAMEN (tâche 96, §2) : ce que le médecin CHERCHE À VÉRIFIER en
    # demandant cet examen. Il répond à une autre question que le commentaire —
    # « à jeun », « sous antibiotiques depuis le 3 » sont des INSTRUCTIONS DE
    # PRÉLÈVEMENT, tandis que « éliminer une anémie » ou « contrôler la fonction
    # rénale » sont des INTENTIONS CLINIQUES. Le laboratoire a besoin des deux :
    # l'une pour exécuter correctement, l'autre pour signaler ce qui compte.
    #
    # Ce n'est PAS la « valeur normale » du catalogue (`Examens.val_normal`),
    # propre à l'examen et non à la demande, qu'on ne remplace ni ne renomme.
    # Trois choses distinctes cohabitent donc, et c'est voulu :
    #   `Examens.val_normal`    -> la fourchette de référence, au CATALOGUE ;
    #   `ExamEffectuez.comment` -> l'instruction de prélèvement, à la DEMANDE ;
    #   `ExamEffectuez.but`     -> l'intention clinique, à la DEMANDE.
    #
    # Nullable et sans défaut : les demandes déjà enregistrées restent valides,
    # et la migration n'invente rien.
    but = models.CharField(max_length=250, blank=True, null=True,
                           verbose_name="But de l'examen")
    # ÉTABLISSEMENT (tâche 105, §2) : « Interne » ou « Externe ».
    #
    # `default='INTERNE'` ET NON NULLABLE, contrairement aux champs ajoutés
    # récemment : c'est ce que la tâche demande (« appliquer Interne par
    # défaut »), et la migration renseigne donc les demandes existantes d'un coup
    # — sans quoi il aurait fallu un `null=True` et un repli à chaque lecture.
    #
    # Les deux codes sont en MAJUSCULES dans `ETABLISSEMENTS_EXAMEN`, comme
    # `statut` et `niveau_urgence` : c'est la convention des choix de ce modèle.
    etablissement = models.CharField(
        max_length=10, choices=ETABLISSEMENTS_EXAMEN, default='INTERNE',
        verbose_name="Établissement",
        help_text="Interne : réalisé dans le centre. Externe : confié à un "
                  "prestataire extérieur.")

    # ORIGINE DE LA DEMANDE (tâche 152) : une demande INTERNE vient d'une
    # consultation médicale ; une demande EXTERNE vient de la réception
    # imagerie, sans consultation. Ce marqueur est indépendant de
    # `etablissement`, qui dit où l'examen est réalisé.
    origine = models.CharField(
        max_length=10,
        choices=(('INTERNE', 'Interne'), ('EXTERNE', 'Externe')),
        default='INTERNE', verbose_name="Origine de la demande",
        help_text="Interne : prescrite en consultation. Externe : réception "
                  "directe au poste d'imagerie.")
    # MÉDECIN DEMANDEUR EXTERNE : texte libre, PORTÉ PAR CHAQUE LIGNE de la
    # demande. Ce n'est pas un compte fictif : le réceptionniste reste dans
    # `user`, tandis que le prescripteur externe est conservé ici.
    medecin_demandeur_externe = models.CharField(
        max_length=150, blank=True, null=True,
        verbose_name="Médecin demandeur externe")
    consultation = models.ForeignKey(Consultation, on_delete=models.SET_NULL, null=True, blank=True)
    # VENUE pendant laquelle l'examen a été demandé, et ÉTAPE qui l'a demandé.
    # Sans elles, on savait qu'une demande appartenait à l'épisode, jamais à
    # quelle visite ni à quel moment du parcours — or une consultation peut
    # couvrir plusieurs venues et le même examen se redemande à la suivante.
    # Nullable : les demandes antérieures restent au niveau de l'épisode.
    passage = models.ForeignKey('Passage', on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='examens', verbose_name="Passage (venue)")
    etape = models.ForeignKey('ConsultationEtape', on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='examens', verbose_name="Étape de consultation")
    # Une DEMANDE n'est PAS un examen fait. Le médecin qui prescrit ne peut donc
    # pas la déclarer réalisée : c'est le laboratoire, en validant son résultat,
    # qui fait avancer ce statut (voir `Labo`).
    statut = models.CharField(max_length=10, choices=STATUTS_DEMANDE_EXAMEN,
                              default='DEMANDE', verbose_name="Statut de la demande")
    MODES_PRISE_EN_CHARGE = (
        ('NON_RENSEIGNE', 'Non renseigné'),
        ('CASH', 'Payé cash'),
        ('CONVENTION', 'Convention tierce payeur'),
        ('ATTENTE_CONVENTION', 'En attente – convention tierce payeur'),
    )
    mode_prise_en_charge = models.CharField(
        max_length=25, choices=MODES_PRISE_EN_CHARGE,
        default='NON_RENSEIGNE', verbose_name="Mode de prise en charge financière")
    tiers_payeur = models.CharField(max_length=150, null=True, blank=True,
                                    verbose_name="Tiers payeur / convention")
    # Qui a validé et quand. Le seul `user` du modèle est le MEDECIN prescripteur
    # (hérité de TimespantedModel) : sans ces deux champs, l'acte de validation
    # lui-même n'était attribuable à personne. Renseignés au passage à REALISE.
    valide_par = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True,
                                   blank=True, related_name='+',
                                   verbose_name="Validé par")
    date_validation = models.DateTimeField(null=True, blank=True,
                                           verbose_name="Date de validation")

    # ------------------------------------------------------------------
    # VALIDATION DU RÉSULTAT (tâche 161)
    #
    # Le statut de réalisation et l'état de validation sont DEUX registres.
    # `validation_statut` porte le second ; il ne remplace jamais `statut`.
    # Un laborantin saisit et soumet, un validateur valide ou retourne pour
    # correction. Les champs de trace ci-dessous disent QUI a fait chaque
    # geste et QUAND, sans écraser l'auteur de la saisie.
    # ------------------------------------------------------------------
    validation_statut = models.CharField(
        max_length=10, choices=STATUTS_VALIDATION_EXAMEN,
        default='BROUILLON', verbose_name="État de validation")
    soumis_par = models.ForeignKey(
        CustomUser, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Soumis par")
    date_soumission = models.DateTimeField(
        null=True, blank=True, verbose_name="Soumis le")
    refuse_par = models.ForeignKey(
        CustomUser, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Retourné par")
    date_refus = models.DateTimeField(
        null=True, blank=True, verbose_name="Retourné le")
    motif_refus = models.CharField(
        max_length=250, blank=True, null=True,
        verbose_name="Motif du retour pour correction")
    # ------------------------------------------------------------------
    # AFFECTATION EN IMAGERIE (tâche 97, §2)
    # ------------------------------------------------------------------
    # Une demande d'imagerie ne part plus directement au poste d'imagerie : un
    # AFFECTATEUR la confie d'abord à un MÉDECIN SPÉCIALISTE, qui en saisira le
    # résultat. Ces cinq champs portent cette étape, et EUX SEULS — le
    # Laboratoire ne les utilise pas et son circuit reste inchangé (§2.E).
    #
    # TOUS NULLABLES, et c'est indispensable : les demandes déjà enregistrées
    # n'ont pas d'affectation, et elles doivent rester consultables et
    # traitables comme avant (§2.E, dernière puce). Aucune donnée n'est reprise,
    # aucune valeur n'est inventée.
    #
    # `specialiste` est une fiche `Medecin`, pas un compte : c'est le praticien
    # qui répond du résultat. `SET_NULL` — désactiver une fiche praticien ne
    # doit pas emporter l'historique des demandes qui lui ont été confiées.
    specialiste = models.ForeignKey('Medecin', on_delete=models.SET_NULL, null=True,
                                    blank=True, related_name='examens_affectes',
                                    verbose_name="Spécialiste affecté")
    # URGENCE : on RÉUTILISE `niveau_urgence`, celui des consultations — même
    # vocabulaire, mêmes libellés, même présentation à l'écran. Un second
    # barème aurait obligé à en maintenir deux, et le médecin lirait deux
    # échelles différentes pour la même idée (§2.C).
    urgence = models.CharField(max_length=10, choices=niveau_urgence, blank=True,
                               null=True, verbose_name="Niveau d'urgence")
    # COMMENTAIRE D'AFFECTATION : ce que l'affectateur dit au spécialiste
    # (« cliché centré sur le genou droit »). Il ne remplace PAS le commentaire
    # clinique du médecin demandeur (`comment`), qui reste la parole du
    # prescripteur : les deux se lisent côte à côte, jamais l'un à la place de
    # l'autre (§2.B).
    commentaire_affectation = models.CharField(
        max_length=250, blank=True, null=True,
        verbose_name="Commentaire d'affectation")
    # TRACE de l'affectation : qui l'a posée et quand. Sans elle, l'affectateur
    # ne pourrait pas « consulter le suivi de l'affectation » (§2.D) — on
    # saurait à qui l'examen est confié, jamais par qui ni depuis quand.
    affecte_par = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True,
                                    blank=True, related_name='+',
                                    verbose_name="Affecté par")
    date_affectation = models.DateTimeField(null=True, blank=True,
                                            verbose_name="Date d'affectation")

    # ORIGINE « FICHE D'APTITUDE PHYSIQUE » (tâche 120, §2.B).
    #
    # POURQUOI UNE RELATION, ET RIEN D'AUTRE. Une consultation d'aptitude peut
    # être une VENUE d'un épisode déjà ouvert pour un autre motif : les examens
    # de la consultation générale et ceux demandés depuis la fiche partagent
    # alors `consultation` et `passage`. Sans marqueur, la section 5 de la fiche
    # afficherait les examens de l'autre contexte. Cette FK NULLABLE distingue
    # les demandes SANS toucher aux lignes existantes (`NULL` = contexte
    # général, comportement historique) ni déplacer aucune donnée.
    #
    # `SET_NULL` : supprimer une fiche ne doit pas emporter les demandes
    # d'examen déjà lancées dans le circuit du laboratoire/de l'imagerie.
    fiche_aptitude = models.ForeignKey(
        'FicheAptitudePhysique', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='examens', verbose_name="Fiche d'aptitude physique")

    # ------------------------------------------------------------------
    # DEMANDE DE LABORATOIRE PAR TYPE (tâche 107, §2.A et §2.B)
    # ------------------------------------------------------------------
    # LE MÉDECIN NE CHOISIT PLUS DES EXAMENS UN À UN AU LABORATOIRE : il choisit
    # un TYPE (« Hématologie — NFS »), puis coche, DANS ce type, les examens à
    # réaliser. Ces deux champs portent ce que le parcours précédent ne savait
    # pas dire — sans quoi le rapport ne pourrait ni regrouper par type (§3.B),
    # ni retrouver les examens réellement demandés sous chaque type.
    #
    # `type_demande` EST LE TYPE, PAS LA CATÉGORIE (`CategorieExamen`) : la
    # hiérarchie du projet est famille -> type -> catégorie, et c'est bien le
    # TYPE que le médecin sélectionne et que le rapport titre.
    #
    # NULLABLE, ET C'EST INDISPENSABLE (§2.B, avant-dernière puce) : les
    # demandes antérieures n'ont pas de type, et l'Imagerie — qui garde son
    # parcours de sélection individuelle (§1.A) — n'en pose pas non plus. Aucune
    # donnée existante n'est réinterprétée, aucune n'est supprimée.
    type_demande = models.ForeignKey('TypeExamen', on_delete=models.SET_NULL,
                                     null=True, blank=True,
                                     related_name='demandes_examens',
                                     verbose_name="Type d'examen demandé")
    # PRIX APPLIQUÉ, FIGÉ À LA DEMANDE (§2.A, avant-dernière puce) : « Enregistre
    # le prix appliqué au moment de la demande afin qu'une modification
    # ultérieure du catalogue ne change pas rétroactivement les montants
    # historiques. » Le recopier est donc VOULU, et non une duplication
    # fautive : c'est une photographie du tarif, pas un second catalogue.
    #
    # IL EST PORTÉ PAR **CHAQUE LIGNE DU MÊME TYPE**, à l'identique : le total
    # d'une prescription additionne les prix par (code, type_demande) DISTINCTS
    # — voir `prix_demande_labo` — et non la somme des lignes. Sans cela, cocher
    # six examens dans « Hématologie » multiplierait le tarif par six, ce que
    # §2.A interdit explicitement : « Le prix d'une demande de Laboratoire
    # correspond au prix du type sélectionné, pas à la somme des prix des
    # examens individuels. »
    prix_applique = models.FloatField(null=True, blank=True,
                                      verbose_name="Prix appliqué (figé)")
    # TAUX HISTORIQUE FIGÉ : un prix libellé en USD ne doit pas être converti
    # avec le taux du jour lors d'un rapport établi plus tard. Le taux est
    # enregistré au moment de la demande/réalisation ; NULL signifie que le
    # taux n'était pas disponible pour une ancienne ligne.
    taux_applique = models.FloatField(null=True, blank=True,
                                      verbose_name="Taux CDF/USD appliqué (figé)")
    # ------------------------------------------------------------------
    # NON-RÉALISATION (tâche 107, §1.C et §2.C)
    # ------------------------------------------------------------------
    # « Si un examen ne peut pas être réalisé, le technicien doit pouvoir lui
    # attribuer un statut explicite justifiant cette situation ». Un motif de la
    # liste FERMÉE `MOTIFS_NON_REALISE`, éventuellement précisé par un texte.
    #
    # NULLABLE, comme les champs ajoutés récemment : une demande ordinaire, et
    # toutes les demandes antérieures, n'en portent pas — et c'est ce que la
    # validation lit pour distinguer « complet » de « en attente ».
    motif_non_realise = models.CharField(max_length=30, choices=MOTIFS_NON_REALISE,
                                         blank=True, null=True,
                                         verbose_name="Motif de non-réalisation")
    # PRÉCISION LIBRE, réservée au motif « AUTRE » — mais acceptée avec
    # n'importe lequel : le laboratoire écrit ce qui s'est réellement passé, et
    # le borner au seul « AUTRE » perdrait l'information dès qu'un motif
    # standard est choisi pour la forme.
    precision_non_realise = models.CharField(max_length=200, blank=True, null=True,
                                             verbose_name="Précision sur la non-réalisation")

    class Meta:
        verbose_name = "Examen Effectué"
        verbose_name_plural = "Examens Effectués"
        indexes = [
            models.Index(fields=['sirccussal', 'patient']),
            models.Index(fields=['sirccussal', 'examen']),
            models.Index(fields=['sirccussal', 'consultation']),
            models.Index(fields=['sirccussal', 'statut']),
            models.Index(fields=['sirccussal', 'validation_statut']),
        ]
        permissions = [
            ('valider_resultat_examen',
             'Peut valider ou retourner les résultats d’examen'),
        ]

    def __str__(self):
        return f"Examen {self.examen.examen if self.examen else 'N/A'} - {self.patient.nom if self.patient else 'N/A'} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"

class HistoriqueDemandeExamen(TimespantedModel):
    """JOURNAL des modifications d'une demande d'examens.

    Une demande est groupée par `code` ; chaque ajout, retrait, annulation ou
    modification laisse une ligne avec l'utilisateur et la date, sans jamais
    effacer l'historique.
    """
    ACTIONS = (
        ('AJOUT', 'Ajout d’examen'),
        ('RETRAIT', 'Retrait d’examen'),
        ('MODIFICATION', 'Modification de la demande'),
        ('ANNULATION', 'Annulation de la demande'),
    )
    consultation = models.ForeignKey(
        'Consultation', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='historique_demandes_examen', verbose_name="Consultation")
    code = models.CharField(max_length=50, blank=True, null=True,
                            verbose_name="Code de la demande")
    examen = models.ForeignKey(
        ExamEffectuez, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='historique_demande', verbose_name="Examen concerné")
    action = models.CharField(max_length=20, choices=ACTIONS,
                              verbose_name="Action")
    libelle_examen = models.CharField(max_length=150, blank=True, null=True,
                                      verbose_name="Examen (copie)")
    details = models.CharField(max_length=250, blank=True, null=True,
                               verbose_name="Détail")

    class Meta:
        verbose_name = "Historique de demande d'examen"
        verbose_name_plural = "Historiques de demandes d'examen"
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['consultation', 'created_at']),
            models.Index(fields=['code', 'created_at']),
        ]

    def __str__(self):
        return '%s — %s' % (self.code or self.consultation_id,
                            self.get_action_display())


class ApplicationGroupeSanguin(TimespantedModel):
    """TRACE de l'application d'un résultat de groupe sanguin au dossier.

    L'application est un geste MÉDICAL distinct de la validation biologique :
    le laboratoire valide un résultat, le médecin décide de l'inscrire dans le
    dossier permanent du patient. Chaque application conserve l'ancienne et la
    nouvelle valeur, l'auteur et la date.
    """
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE,
                                related_name='applications_groupe_sanguin',
                                verbose_name="Patient")
    examen = models.ForeignKey(ExamEffectuez, on_delete=models.SET_NULL,
                               null=True, blank=True,
                               related_name='applications_groupe_sanguin',
                               verbose_name="Examen")
    resultat = models.ForeignKey('ResultatPatient', on_delete=models.SET_NULL,
                                 null=True, blank=True,
                                 related_name='applications_groupe_sanguin',
                                 verbose_name="Résultat appliqué")
    ancien_groupe = models.CharField(max_length=3, blank=True, null=True,
                                     verbose_name="Ancien groupe")
    nouveau_groupe = models.CharField(max_length=3, verbose_name="Nouveau groupe")

    class Meta:
        verbose_name = "Application de groupe sanguin"
        verbose_name_plural = "Applications de groupe sanguin"
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['patient', 'created_at']),
            models.Index(fields=['examen', 'created_at']),
        ]

    def __str__(self):
        return '%s : %s' % (self.patient_id, self.nouveau_groupe)


class ResultatPatient(TimespantedModel):
    code = models.CharField(max_length=50, null=True, blank=True)
    examEffect = models.ForeignKey(ExamEffectuez, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Examen effectué")
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL, null=True, blank=True)
    resultat = models.TextField(blank=True, null=True, verbose_name="Résultat")
    interpretation = models.TextField(blank=True, null=True, verbose_name="Interprétation")
    # PIÈCE JOINTE (tâche 71) : l'imagerie produit une image ou un compte rendu
    # scanné, que le texte seul ne peut pas porter. Un FileField et non une
    # ImageField : le compte rendu peut être un PDF, pas seulement une image.
    # Le patient, la consultation et l'examen se déduisent déjà de `examEffect` —
    # les dupliquer ici créerait deux sources de vérité pour la même chose.
    fichier = models.FileField(upload_to='examens/%Y/%m/', blank=True, null=True,
                               verbose_name="Image / fichier")

    # RAPPORT PDF GÉNÉRÉ (tâche 176) : le document institutionnel produit à
    # partir du protocole et de la conclusion. Il est distinct du fichier
    # importé (`fichier`), qui reste la pièce d'origine du spécialiste.
    rapport_pdf = models.FileField(
        upload_to='rapports_imagerie/%Y/%m/', blank=True, null=True,
        verbose_name="Rapport d'imagerie généré")
    rapport_genere_at = models.DateTimeField(
        null=True, blank=True, verbose_name="Rapport généré le")

    class Meta:
        verbose_name = "Résultat Patient"
        verbose_name_plural = "Résultats Patients"
        indexes = [
            models.Index(fields=['sirccussal', 'patient']),
            models.Index(fields=['sirccussal', 'examEffect']),
        ]

    def __str__(self):
        return f"Résultat {self.patient.nom if self.patient else 'N/A'} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"


class HistoriqueValidationExamen(TimespantedModel):
    """JOURNAL des gestes de validation d'un résultat d'examen.

    Chaque saisie, soumission, validation, correction ou retour laisse une
    ligne : on ne peut donc pas modifier ou valider un résultat en silence.
    `created_at` et `user` viennent de `TimespantedModel` ; `sirccussal` est
    figé comme partout dans le projet.
    """
    examen = models.ForeignKey(
        'ExamEffectuez', on_delete=models.CASCADE,
        related_name='historique_validation', verbose_name="Examen")
    action = models.CharField(max_length=20, choices=ACTIONS_VALIDATION_EXAMEN,
                              verbose_name="Action")
    ancien_etat = models.CharField(max_length=10, blank=True, null=True,
                                   verbose_name="Ancien état de validation")
    nouvel_etat = models.CharField(max_length=10, blank=True, null=True,
                                   verbose_name="Nouvel état de validation")
    commentaire = models.CharField(max_length=250, blank=True, null=True,
                                   verbose_name="Commentaire")

    class Meta:
        verbose_name = "Historique de validation d'examen"
        verbose_name_plural = "Historiques de validation d'examen"
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['examen', 'created_at']),
            models.Index(fields=['action', 'created_at']),
        ]

    def __str__(self):
        return '%s — %s' % (self.examen_id, self.get_action_display())


class RapportExamen(TimespantedModel):
    """LE RAPPORT GLOBAL D'UNE PRESCRIPTION D'EXAMENS (tâche 107, §3.C).

    POURQUOI UN MODÈLE, ET NON TROIS CHAMPS DE PLUS SUR `ResultatPatient`.
    `ResultatPatient` est le résultat d'UN examen : il y en a autant que de
    lignes, et y écrire une conclusion la répéterait sur chacune — exactement ce
    que §3.C interdit (« La Conclusion concerne l'ensemble des examens du
    rapport, et non une répétition indépendante sur chaque ligne »).

    LA CLÉ EST LE `code`, comme partout ailleurs dans ce circuit : un `code`
    identifie UNE prescription entière — c'est déjà lui qui regroupe la file du
    laboratoire, la fiche d'examens prescrits et le détail lu par le médecin.
    Aucun identifiant nouveau n'est donc inventé, et rien n'est dénormalisé.

    LES TROIS CHAMPS SONT FACULTATIFS (§3.C) : leur absence ne bloque jamais la
    validation, et le rapport n'affiche une section que si elle porte une valeur.

    L'INTERPRÉTATION EXISTANTE EST CONSERVÉE. Le champ
    `ResultatPatient.interpretation` reste en place et continue d'être lu par les
    écrans qui l'affichent ; celui-ci est l'interprétation du RAPPORT, saisie par
    le technicien au moment de valider l'ensemble. Les deux cohabitent, et aucune
    donnée déjà enregistrée n'est déplacée.
    """

    # Le code de la prescription regroupée (`ExamEffectuez.code`). Indexé : c'est
    # par lui qu'on relit le rapport, et par lui qu'on vérifie son unicité.
    code = models.CharField(max_length=50, verbose_name="Code de la prescription")
    # FAMILLE du rapport : le rapport d'un bilan biologique n'est pas celui d'un
    # compte rendu d'imagerie. Non nullable, avec la même valeur de repli que le
    # reste du circuit.
    famille = models.CharField(max_length=15, choices=FAMILLES_EXAMEN,
                               default='LABORATOIRE',
                               verbose_name="Famille (Laboratoire / Imagerie)")
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='rapports_examens',
                                verbose_name="Patient")
    consultation = models.ForeignKey(Consultation, on_delete=models.SET_NULL, null=True,
                                     blank=True, related_name='rapports_examens',
                                     verbose_name="Consultation")

    # LES TROIS CHAMPS DU RAPPORT GLOBAL — tous facultatifs par construction
    # (`blank=True`, `null=True`), comme §3.C l'exige.
    interpretation = models.TextField(blank=True, null=True, verbose_name="Interprétation")
    observations = models.TextField(blank=True, null=True, verbose_name="Observations")
    conclusion = models.TextField(blank=True, null=True, verbose_name="Conclusion")

    # CATÉGORIE GLOBALE DE LA DEMANDE (tâche 111) — A, B, C…
    #
    # ELLE VIT ICI, ET NULLE PART AILLEURS, parce que ce modèle est DÉJÀ « une
    # ligne par demande » : sa clé est le couple (code, famille), et le `code`
    # identifie la demande entière. La catégorie s'applique donc à tous ses types
    # et à tous ses examens sans qu'on ait à la recopier — il n'y a rien à
    # répéter, et rien qui puisse diverger d'une ligne à l'autre.
    #
    # ELLE EST POSÉE PAR LE MÉDECIN, à la création de la demande, alors que le
    # reste de ce modèle est rempli par le laboratoire au moment de valider. La
    # ligne peut donc exister AVANT tout résultat : c'est le seul état où elle
    # ne porte ni validation ni commentaire, et `rapport_labo_pdf` continue de
    # décider de l'impression sur les RÉSULTATS ENREGISTRÉS, jamais sur
    # l'existence de cette ligne.
    #
    # NULLABLE, comme tout ce qui est ajouté après coup : les demandes
    # antérieures n'ont pas de catégorie, et la tâche demande de « continuer à
    # l'afficher normalement sans inventer de valeur ».
    categorie_demande = models.ForeignKey(
        'CategorieDemande', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='rapports', verbose_name="Catégorie de la demande")

    # QUI A VALIDÉ LE RAPPORT, ET QUAND. Le seul `user` du modèle est l'auteur de
    # la dernière écriture (hérité de `TimespantedModel`) ; sans ces deux champs,
    # l'acte de validation du rapport ne serait attribuable à personne — même
    # raison que sur `ExamEffectuez`.
    valide_par = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True,
                                   blank=True, related_name='+',
                                   verbose_name="Validé par")
    date_validation = models.DateTimeField(null=True, blank=True,
                                           verbose_name="Date de validation")

    class Meta:
        verbose_name = "Rapport d'examens"
        verbose_name_plural = "Rapports d'examens"
        # UN SEUL RAPPORT PAR (code, famille) : réenregistrer les champs globaux
        # met à jour la même ligne, il ne s'en crée pas une seconde. La
        # contrainte est en base, et non seulement dans la vue — deux requêtes
        # concurrentes ne peuvent pas produire deux rapports pour une
        # prescription.
        constraints = [
            models.UniqueConstraint(fields=['code', 'famille'],
                                    name='rapport_examen_unique_par_code'),
        ]
        indexes = [
            models.Index(fields=['sirccussal', 'code']),
            models.Index(fields=['sirccussal', 'patient']),
        ]

    def __str__(self):
        return f"Rapport {self.code} ({self.famille})"

    @property
    def a_des_commentaires(self):
        """Le rapport porte-t-il au moins une des trois sections facultatives ?

        Sert au GABARIT et au rendu PDF : une section vide ne s'affiche pas, et
        un rapport sans aucune des trois ne doit pas imprimer de titres vides.
        """
        return any(s and s.strip() for s in
                   (self.interpretation, self.observations, self.conclusion))


TYPE_OPERATION = (
    ('ENTREE', 'Entrée'),
    ('SORTIE', 'Sortie'),
)

class Reference(TimespantedModel):
    """Modèle pour les références (consultations, examens, états de besoin)"""
    libele_ref = models.CharField(max_length=100, verbose_name="Libellé Référence")
    description_ref = models.TextField(blank=True, null=True, verbose_name="Description")
    nom_ref = models.CharField(max_length=100, blank=True, null=True, verbose_name="Nom Référence")
    consultation = models.ForeignKey(Consultation, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Consultation")
    examen = models.ForeignKey('ExamEffectuez', on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Examen")
    etat_besoin = models.ForeignKey(etatbesoin, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="État de besoin")
    
    class Meta:
        verbose_name = "Référence"
        verbose_name_plural = "Références"
        indexes = [
            models.Index(fields=['sirccussal', 'consultation']),
            models.Index(fields=['sirccussal', 'examen']),
            models.Index(fields=['sirccussal', 'etat_besoin']),
        ]
    
    def __str__(self):
        return f"{self.libele_ref} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"


class Caisse(TimespantedModel):
    """Modèle pour la gestion de la caisse"""
    date_op = models.DateField(verbose_name="Date Opération", auto_now_add=True)
    date_mouvement = models.DateTimeField(verbose_name="Date Mouvement", auto_now_add=True)
    type_operation = models.CharField(max_length=10, choices=TYPE_OPERATION, verbose_name="Type Opération")
    reference = models.ForeignKey(Reference, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Référence")
    libelle_consultation = models.CharField(max_length=200, blank=True, null=True, verbose_name="Libellé Consultation")
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Patient")
    montant_dollars = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name="Montant USD")
    taux_jour = models.DecimalField(max_digits=10, decimal_places=2, default=1, verbose_name="Taux du jour")
    montant_francs = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name="Montant FC")
    
    class Meta:
        verbose_name = "Caisse"
        verbose_name_plural = "Caisses"
        indexes = [
            models.Index(fields=['sirccussal', 'date_op']),
            models.Index(fields=['sirccussal', 'type_operation']),
            models.Index(fields=['sirccussal', 'patient']),
        ]
    
    def save(self, *args, **kwargs):
        # Calculer automatiquement le montant en francs
        if self.montant_dollars and self.taux_jour:
            self.montant_francs = self.montant_dollars * self.taux_jour
        super().save(*args, **kwargs)
    
    def __str__(self):
        return f"{self.type_operation} - {self.montant_dollars} USD - {self.date_op} - {self.sirccussal.designation if self.sirccussal else 'N/A'}"


class ReservationConsultation(models.Model):
    """
    Modèle pour les réservations de consultation depuis l'espace public.
    Une réservation n'est pas un patient confirmé ni une consultation.
    """
    STATUT_CHOICES = (
        ('pending', 'En attente'),
        ('confirmed', 'Confirmée'),
        ('cancelled', 'Annulée'),
        ('expired', 'Expirée'),
    )
    
    # Informations du demandeur
    nom = models.CharField(max_length=100, verbose_name="Nom complet")
    telephone = models.CharField(max_length=50, verbose_name="Téléphone")
    email = models.EmailField(max_length=100, blank=True, null=True, verbose_name="Email")
    
    # Informations patient (pour faciliter la création)
    sexe = models.CharField(max_length=50, blank=True, null=True, choices=sexe, verbose_name="Sexe")
    statut_patient = models.CharField(max_length=50, blank=True, null=True, verbose_name="Statut patient")
    date_nais = models.CharField(max_length=50, blank=True, null=True, verbose_name="Date de naissance")
    etat_civil = models.CharField(max_length=50, blank=True, null=True, choices=etat, verbose_name="État civil")
    adresse = models.CharField(max_length=50, blank=True, null=True, verbose_name="Adresse")
    taille = models.CharField(max_length=50, blank=True, null=True, verbose_name="Taille")
    
    # Détails de la réservation
    motif = models.TextField(verbose_name="Motif de consultation")
    specialite = models.CharField(max_length=100, blank=True, null=True, verbose_name="Spécialité demandée")
    medecin = models.ForeignKey(Medecin, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Médecin souhaité")
    date_souhaitee = models.DateField(verbose_name="Date souhaitée")
    
    # Gestion de la réservation
    statut = models.CharField(max_length=20, choices=STATUT_CHOICES, default='pending', verbose_name="Statut")
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Patient créé")
    consultation = models.ForeignKey(Consultation, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Consultation créée")
    
    # Métadonnées
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Date de réservation")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Dernière modification")
    confirmed_by = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Confirmé par")
    confirmed_at = models.DateTimeField(null=True, blank=True, verbose_name="Date de confirmation")
    notes = models.TextField(blank=True, null=True, verbose_name="Notes internes")
    sirccussal = models.ForeignKey(Sirccussal, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Succursale")
    
    class Meta:
        verbose_name = "Réservation de consultation"
        verbose_name_plural = "Réservations de consultation"
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['statut', 'created_at']),
            models.Index(fields=['telephone']),
            models.Index(fields=['sirccussal', 'statut']),
        ]
    
    def __str__(self):
        return f"{self.nom} - {self.telephone} ({self.get_statut_display()})"

class Droit(models.Model):
    class Meta:
        permissions = (
            ('labo', 'Permission de teste'),
            ('examiner', 'Permission examiner'),
            ('view_all_sirccussal', 'Voir toutes les succursales'),
            ('manage_sirccussal', 'Gérer les succursales'),
            ('caisse_entree', 'Entrée caisse'),
            ('caisse_sortie', 'Sortie caisse'),
            ('caisse_rapport', 'Rapport caisse'),
        )


# ===========================================================================
# CERTIFICAT D'APTITUDE MÉDICALE AU POSTE (tâche 121)
# ===========================================================================
# DEUX TABLES, ET RIEN DE PLUS :
#   * `CompteurCertificat` porte la SÉQUENCE par (année, catégorie). Il est
#     verrouillé par `select_for_update` à la délivrance, ce qui rend les
#     délivrances simultanées sûres ;
#   * `CertificatAptitude` est la DÉLIVRANCE elle-même : référence unique,
#     instantané JSON du contenu, médecin signataire, date de délivrance.
#
# L'instantané est indispensable : modifier la fiche après coup ne doit JAMAIS
# changer un certificat déjà délivré. On ne recopie donc que les informations
# nécessaires au document, pas tout le dossier médical.

class CompteurCertificat(models.Model):
    """Compteur séquentiel des certificats, par ANNÉE et CATÉGORIE."""
    annee = models.PositiveIntegerField(verbose_name="Année")
    categorie = models.CharField(max_length=50, verbose_name="Catégorie")
    dernier = models.PositiveIntegerField(default=0, verbose_name="Dernier numéro")

    class Meta:
        verbose_name = "Compteur de certificat"
        verbose_name_plural = "Compteurs de certificat"
        unique_together = [('annee', 'categorie')]

    def __str__(self):
        return f"{self.categorie}/{self.annee} : {self.dernier}"


class CertificatAptitude(TimespantedModel):
    """Un certificat DÉLIVRÉ — document figé, jamais réécrit.

    `contenu` est l'instantané JSON des informations imprimées (identité
    minimale du patient, médecin signataire, conclusion, restrictions, date,
    référence). Le rapport d'un certificat délivré lit CET instantané, jamais
    la fiche vivante.
    """
    reference = models.CharField(max_length=60, unique=True,
                                 verbose_name="Référence du certificat")
    annee = models.PositiveIntegerField(verbose_name="Année de délivrance")
    categorie = models.CharField(max_length=50, verbose_name="Catégorie")
    sequence = models.PositiveIntegerField(verbose_name="Numéro de séquence")
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL, null=True,
                                blank=True, related_name='certificats_aptitude',
                                verbose_name="Patient")
    consultation = models.ForeignKey(Consultation, on_delete=models.SET_NULL,
                                     null=True, blank=True,
                                     related_name='certificats_aptitude',
                                     verbose_name="Consultation")
    # Référence par CHAÎNE : la fiche d'aptitude est définie plus bas dans ce
    # module, et Django résout la relation à la fin du chargement.
    fiche = models.ForeignKey('FicheAptitudePhysique', on_delete=models.SET_NULL,
                              null=True, blank=True,
                              related_name='certificats',
                              verbose_name="Fiche d'aptitude")
    date_delivrance = models.DateTimeField(default=timezone.now,
                                           verbose_name="Date de délivrance")
    medecin_signataire = models.ForeignKey(Medecin, on_delete=models.SET_NULL,
                                           null=True, blank=True,
                                           related_name='certificats_delivres',
                                           verbose_name="Médecin signataire")
    contenu = models.TextField(verbose_name="Contenu délivré (instantané JSON)")

    class Meta:
        verbose_name = "Certificat d'aptitude"
        verbose_name_plural = "Certificats d'aptitude"
        ordering = ['-date_delivrance', '-id']
        constraints = [
            models.UniqueConstraint(fields=['annee', 'categorie', 'sequence'],
                                    name='certificat_sequence_unique'),
        ]
        indexes = [
            models.Index(fields=['consultation']),
            models.Index(fields=['patient']),
            models.Index(fields=['sirccussal', 'date_delivrance']),
        ]

    def __str__(self):
        return self.reference


# ===========================================================================
# MÉDECINE DU TRAVAIL — CONSULTATIONS D'APTITUDE PHYSIQUE (tâche 117)
# ===========================================================================
# RÉUTILISATION AVANT TOUT : la fiche ci-dessous ne duplique NI l'identité du
# patient, NI les constantes, NI les antécédents historiques, NI les examens.
# Elle est un COMPLÉMENT de la `Consultation` existante :
#
#   Patient ── Consultation ── Passage (la venue)
#                    │
#                    └── FicheAptitudePhysique (1 pour 1)
#                             ├── risques (M2M)
#                             ├── EPI (M2M)
#                             └── antécédents cochés (M2M vers les options de
#                                 l'étape « Antécédents » — même catalogue)
#
# L'identification d'une consultation d'aptitude passe par le SERVICE
# (`ServiceSoin.code = 'APTITUDE_PHYSIQUE'`), porté par la consultation à
# l'ouverture ou par la venue. Aucun nouveau type de consultation n'est créé.

APTITUDES = (
    ('APTE', 'Apte au poste'),
    ('APTE_RESTRICTIONS', 'Apte avec restrictions'),
    ('INAPTE_TEMPORAIRE', 'Inapte temporairement'),
    ('INAPTE', 'Inapte'),
)
APTITUDES_CODES = frozenset(code for code, _ in APTITUDES)

# PARCOURS DE LA FICHE MÉDECINE DU TRAVAIL.
PARCOURS_FICHE = (
    ('APTITUDE', 'Aptitude physique'),
    ('TRAVAIL', 'Consultation médecine du travail'),
)


class RisqueProfessionnel(TimespantedModel):
    """Référentiel des risques professionnels (tâche 117, phase 4, section 2).

    Administrable et cloisonné par société, comme les autres référentiels : une
    nouvelle option s'ajoute depuis l'admin, sans modification du code.
    """
    code = models.CharField(max_length=50, blank=True, null=True, verbose_name="Code")
    designation = models.CharField(max_length=150, blank=True, null=True,
                                   verbose_name="Désignation")
    ordre = models.PositiveIntegerField(default=0, verbose_name="Ordre")
    actif = models.BooleanField(default=True, verbose_name="Actif")

    class Meta:
        verbose_name = "Risque professionnel"
        verbose_name_plural = "Risques professionnels"
        ordering = ['ordre', 'designation', 'id']
        indexes = [
            models.Index(fields=['sirccussal', 'actif']),
        ]

    def __str__(self):
        return self.designation or self.code or "Risque"


class EPI(TimespantedModel):
    """Référentiel des équipements de protection individuelle (section 2)."""
    code = models.CharField(max_length=50, blank=True, null=True, verbose_name="Code")
    designation = models.CharField(max_length=150, blank=True, null=True,
                                   verbose_name="Désignation")
    ordre = models.PositiveIntegerField(default=0, verbose_name="Ordre")
    actif = models.BooleanField(default=True, verbose_name="Actif")

    class Meta:
        verbose_name = "EPI"
        verbose_name_plural = "EPI"
        ordering = ['ordre', 'designation', 'id']
        indexes = [
            models.Index(fields=['sirccussal', 'actif']),
        ]

    def __str__(self):
        return self.designation or self.code or "EPI"


class FicheAptitudePhysique(TimespantedModel):
    """La fiche complémentaire d'une consultation d'aptitude physique.

    ELLE NE REMPLACE PAS LA CONSULTATION : elle s'y ajoute, et c'est la
    consultation qui porte l'identité, les constantes, les examens et la
    validation. Une seule fiche par consultation (`OneToOne`) ; `passage`
    désigne la VENUE qui a motivé la fiche, sans la rendre obligatoire (les
    fiches peuvent être ouvertes depuis une consultation dont la venue n'est
    pas encore rattachée).

    LES ANTÉCÉDENTS HISTORIQUES ne sont PAS recopiés : ils sont lus dans les
    exécutions de l'étape « Antécédents » des consultations précédentes. Le
    champ `antecedents` ci-dessous ne porte que la sélection CONFIRMÉE PENDANT
    CETTE CONSULTATION, et `antecedents_renseignes` distingue « rien de coché »
    de « section jamais renseignée » — la tâche interdit de lire un champ vide
    comme l'absence d'antécédent.

    LES ÉVALUATIONS CLINIQUES SONT TRIVALENTES (`null=True`) : vrai = normal,
    faux = anormal, null = non renseigné. Un booléen `default=False` aurait
    confondu « anormal » et « pas encore examiné ».

    LA VALIDATION RÉUTILISE CELLE DE LA CONSULTATION : `statut`,
    `cloture_par` et `date_cloture` restent la source de vérité. Aucune
    signature numérique n'est inventée.
    """

    consultation = models.OneToOneField(
        Consultation, on_delete=models.CASCADE,
        related_name='aptitude_physique', verbose_name="Consultation")
    # La VENUE qui a motivé la fiche. Le service d'aptitude peut être porté par
    # le passage et non par l'épisode (patient déjà suivi pour autre chose), et
    # cette référence permet de retrouver le motif et les constantes du jour.
    passage = models.ForeignKey(
        Passage, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='fiches_aptitude', verbose_name="Passage (venue)")

    # PARCOURS : aptitude physique ou consultation médecine du travail.
    # Les deux utilisent la même fiche, le même mécanisme d'examens et la même
    # validation ; ce champ distingue les interfaces et les champs médicaux.
    parcours = models.CharField(max_length=20, choices=PARCOURS_FICHE,
                                default='APTITUDE', verbose_name="Parcours")

    # --- Section 1 : informations professionnelles -------------------------
    # Les champs restent LIBRES : `Patient` n'a que `profession`, et les
    # référentiels `Contrat`/`Division` ne sont pas saisis par le formulaire
    # patient. On préremplit depuis eux quand ils existent, sans imposer une
    # restructuration du dossier patient.
    employeur = models.CharField(max_length=150, blank=True, null=True,
                                 verbose_name="Employeur")
    departement = models.CharField(max_length=150, blank=True, null=True,
                                   verbose_name="Service / département")
    poste = models.CharField(max_length=150, blank=True, null=True,
                             verbose_name="Poste / fonction")

    # --- Section 2 : poste, tâches et risques ------------------------------
    taches_principales = models.TextField(blank=True, null=True,
                                          verbose_name="Tâches principales")
    risques = models.ManyToManyField(
        RisqueProfessionnel, blank=True, related_name='fiches_aptitude',
        verbose_name="Risques professionnels")
    autres_risques = models.TextField(blank=True, null=True,
                                      verbose_name="Autres risques ou contraintes")
    epi = models.ManyToManyField(
        EPI, blank=True, related_name='fiches_aptitude',
        verbose_name="Équipements de protection individuelle")
    autres_epi = models.CharField(max_length=250, blank=True, null=True,
                                  verbose_name="Autres équipements")

    # --- Section 3 : antécédents et données médicales ----------------------
    # MÊME CATALOGUE que l'étape « Antécédents » (`EtapeChampOption`) : aucune
    # seconde liste n'est créée. L'historique reste dans les exécutions
    # précédentes ; ici, c'est la sélection de CETTE consultation.
    antecedents = models.ManyToManyField(
        EtapeChampOption, blank=True, related_name='fiches_aptitude',
        verbose_name="Antécédents confirmés à cette consultation")
    antecedents_renseignes = models.BooleanField(
        default=False, verbose_name="Section antécédents renseignée",
        help_text="Distingue « aucun antécédent coché » de « section jamais remplie ».")
    antecedents_precisions = models.TextField(blank=True, null=True,
                                              verbose_name="Antécédents / précisions")
    traitements_en_cours = models.TextField(blank=True, null=True,
                                            verbose_name="Traitements en cours")
    antecedents_professionnels = models.TextField(
        blank=True, null=True, verbose_name="Antécédents professionnels pertinents")

    # --- Section 4 : examen clinique ---------------------------------------
    # TRI-ÉTAT : True = normal, False = anormal, None = non renseigné.
    etat_general_normal = models.BooleanField(null=True, blank=True,
                                              verbose_name="État général normal")
    cardiovasculaire_normal = models.BooleanField(null=True, blank=True,
                                                  verbose_name="Cardiovasculaire normal")
    respiratoire_normal = models.BooleanField(null=True, blank=True,
                                              verbose_name="Respiratoire normal")
    locomoteur_normal = models.BooleanField(null=True, blank=True,
                                            verbose_name="Locomoteur normal")
    neurologique_normal = models.BooleanField(null=True, blank=True,
                                              verbose_name="Neurologique normal")
    orl_audition_normal = models.BooleanField(null=True, blank=True,
                                              verbose_name="ORL / audition normale")
    vision_od = models.CharField(max_length=50, blank=True, null=True,
                                 verbose_name="Vision OD")
    vision_og = models.CharField(max_length=50, blank=True, null=True,
                                 verbose_name="Vision OG")
    observations_cliniques = models.TextField(blank=True, null=True,
                                              verbose_name="Observations cliniques")

    # --- Section 5 : synthèse des examens ----------------------------------
    # Les RÉSULTATS restent dans `ResultatPatient` ; ici, seulement la synthèse
    # rédigée par le médecin pour la fiche.
    resultats_interpretation = models.TextField(
        blank=True, null=True, verbose_name="Résultats / interprétation")
    # SECTION 5 RENSEIGNÉE (tâche 120, §4) : même logique que les antécédents.
    # Une consultation d'aptitude peut n'avoir demandé AUCUN examen : la section
    # reste alors valide, mais le médecin doit l'avoir enregistrée. Ce drapeau
    # distingue « aucun examen » de « section oubliée ».
    examens_renseignes = models.BooleanField(
        default=False, verbose_name="Section examens renseignée")

    # --- Section 6 : synthèse et aptitude ----------------------------------
    elements_medicaux = models.TextField(blank=True, null=True,
                                         verbose_name="Éléments médicaux pertinents")
    compatibilite_poste = models.TextField(
        blank=True, null=True, verbose_name="Compatibilité avec les exigences du poste")
    conclusion_medicale = models.TextField(blank=True, null=True,
                                           verbose_name="Conclusion médicale")
    aptitude = models.CharField(max_length=30, choices=APTITUDES,
                                blank=True, null=True, verbose_name="Aptitude")
    restrictions = models.TextField(blank=True, null=True,
                                    verbose_name="Restrictions / aménagements")
    recommandations = models.TextField(blank=True, null=True,
                                       verbose_name="Recommandations / suivi")
    date_reevaluation = models.DateField(null=True, blank=True,
                                         verbose_name="Date de réévaluation")

    # --- Consultation médecine du travail : étapes 3 à 7 ------------------
    # Tous nullables : les fiches d'aptitude existantes restent valides.
    anamnese_histoire = models.TextField(blank=True, null=True,
                                         verbose_name="Anamnèse — histoire")
    anamnese_evolution = models.TextField(blank=True, null=True,
                                          verbose_name="Anamnèse — évolution")
    anamnese_complementaire = models.TextField(
        blank=True, null=True, verbose_name="Anamnèse — compléments")
    contraintes_physiques = models.TextField(
        blank=True, null=True, verbose_name="Contraintes physiques")
    contraintes_posturales = models.TextField(
        blank=True, null=True, verbose_name="Contraintes posturales")
    expositions_risques = models.TextField(
        blank=True, null=True, verbose_name="Exposition aux risques professionnels")
    contraintes_environnementales = models.TextField(
        blank=True, null=True, verbose_name="Contraintes environnementales")
    difficultes_travail = models.TextField(
        blank=True, null=True, verbose_name="Difficultés dans le travail")
    poste_observations = models.TextField(
        blank=True, null=True, verbose_name="Observations sur le poste")
    evaluation_fonctionnelle = models.TextField(
        blank=True, null=True, verbose_name="Évaluation fonctionnelle")
    decision_travail = models.TextField(
        blank=True, null=True, verbose_name="Décision de médecine du travail")
    date_debut_repos = models.DateField(null=True, blank=True,
                                        verbose_name="Début du repos")
    date_fin_repos = models.DateField(null=True, blank=True,
                                      verbose_name="Fin du repos")
    date_reprise = models.DateField(null=True, blank=True,
                                    verbose_name="Date de reprise")
    recommandations_professionnelles = models.TextField(
        blank=True, null=True, verbose_name="Recommandations professionnelles")
    documents_produits = models.TextField(
        blank=True, null=True, verbose_name="Documents médicaux produits")
    consignes_suivi = models.TextField(blank=True, null=True,
                                       verbose_name="Consignes de suivi")
    date_prochain_controle = models.DateField(
        null=True, blank=True, verbose_name="Date du prochain contrôle")
    orientation_suivi = models.CharField(
        max_length=150, blank=True, null=True, verbose_name="Orientation")
    suivi_observations = models.TextField(
        blank=True, null=True, verbose_name="Observations de suivi")

    # ------------------------------------------------------------------
    # VALIDATION MÉDICALE DE LA FICHE (tâche 120, §3)
    # ------------------------------------------------------------------
    # ELLE EST DISTINCTE DE LA CLÔTURE DE LA CONSULTATION. « Valider la fiche »
    # atteste la conclusion d'aptitude ; « Clôturer la consultation » termine
    # l'épisode de soin avec le mécanisme existant (`statut`, `cloture_par`,
    # `date_cloture`). Les deux actions ont leurs propres messages, et la
    # clôture peut suivre la validation sans les confondre.
    #
    # Même patron que `RapportExamen` : deux champs nullables, aucune reprise
    # de données, et une fiche antérieure reste valide.
    valide_par = models.ForeignKey(
        'parametrage.CustomUser', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Validée par")
    date_validation = models.DateTimeField(null=True, blank=True,
                                           verbose_name="Date de validation")

    class Meta:
        verbose_name = "Fiche d'aptitude physique"
        verbose_name_plural = "Fiches d'aptitude physique"
        indexes = [
            models.Index(fields=['sirccussal', 'aptitude']),
            models.Index(fields=['date_reevaluation']),
        ]

    def __str__(self):
        return ("Fiche d'aptitude — %s (consultation %s)"
                % (self.consultation.patient.nom if self.consultation
                   and self.consultation.patient else 'patient inconnu',
                   self.consultation_id))

    @property
    def validee(self):
        """La fiche a-t-elle été validée médicalement ?

        C'est la validation DE LA FICHE (`date_validation`), distincte de la
        clôture de la consultation : la fiche peut être validée alors que
        l'épisode est encore ouvert, et la clôture reste une action séparée.
        """
        return bool(self.date_validation)

    @property
    def consultation_close(self):
        return bool(self.consultation and self.consultation.statut == 'TERMINEE')

    @property
    def restrictions_obligatoires(self):
        return self.aptitude == 'APTE_RESTRICTIONS'


class ModificationFicheAptitude(models.Model):
    """Journal des corrections apportées à une fiche d'aptitude (tâche 132).

    UNE FICHE VALIDÉE RESTE MODIFIABLE. Comme la validation n'est pas retirée
    par une correction, il faut pouvoir dire QUI a changé QUOI et QUAND : c'est
    le rôle de ce journal, écrit à chaque enregistrement de section qui modifie
    réellement quelque chose.

    `champs` est un JSON `{nom: {"avant": ..., "apres": ...}}`. Il ne recopie
    aucune autre donnée médicale : les valeurs sont lues sur la fiche au moment
    de l'écriture, et le journal suit la fiche si celle-ci disparaît.

    LE CERTIFICAT DÉJÀ DÉLIVRÉ N'EST PAS TOUCHÉ : il garde son instantané.
    Une nouvelle délivrance crée une nouvelle référence (mécanisme existant).
    """

    fiche = models.ForeignKey(
        'FicheAptitudePhysique', on_delete=models.CASCADE,
        related_name='modifications', verbose_name="Fiche d'aptitude")
    consultation = models.ForeignKey(
        Consultation, on_delete=models.CASCADE, related_name='+',
        verbose_name="Consultation")
    utilisateur = models.ForeignKey(
        'parametrage.CustomUser', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Modifiée par")
    section = models.CharField(max_length=20, verbose_name="Section")
    fiche_validee = models.BooleanField(
        default=False,
        verbose_name="Fiche validée au moment de la modification")
    champs = models.TextField(verbose_name="Champs modifiés (JSON)")
    created_at = models.DateTimeField(auto_now_add=True,
                                      verbose_name="Date et heure")

    class Meta:
        verbose_name = "Modification de fiche d'aptitude"
        verbose_name_plural = "Modifications de fiche d'aptitude"
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['fiche', 'created_at']),
        ]

    def __str__(self):
        return "Fiche %s — section %s — %s" % (
            self.fiche_id, self.section, self.created_at)


# ===========================================================================
# VENTES EXTERNES — PHARMACIE (tâche 134)
# ===========================================================================
# CIRCUIT INDÉPENDANT des prescriptions internes. Il ne crée AUCUN second
# système de stock : chaque ligne produit un `Fmvts` de sortie (ajustement
# `VTE`, déjà compté par `getstockproduit` et `pharmacie_stats`), et une
# annulation produit un `Fmvts` d'entrée (`ENTD`) sans effacer l'original.
#
# L'ACHETEUR PEUT ÊTRE UN PATIENT EXISTANT ou un simple nom libre. Aucun
# patient n'est créé automatiquement pour un acheteur occasionnel.
#
# LES LIGNES CONSERVENT UNE COPIE STABLE (désignation, emballage, prix) : une
# facture réimprimée plus tard ne dépend ni du catalogue actuel ni des prix
# modifiés depuis.

class CompteurVenteExterne(models.Model):
    """Compteur séquentiel des ventes externes, par année."""
    annee = models.PositiveIntegerField(unique=True, verbose_name="Année")
    dernier = models.PositiveIntegerField(default=0, verbose_name="Dernier numéro")

    class Meta:
        verbose_name = "Compteur de vente externe"
        verbose_name_plural = "Compteurs de vente externe"

    def __str__(self):
        return f"{self.annee} : {self.dernier}"


class VenteExterne(TimespantedModel):
    """Une vente externe VALIDÉE — document financier figé.

    Une vente validée est DÉFINITIVEMENT VERROUILLÉE : aucun écran de
    modification n'existe. La correction passe par une annulation distincte
    (`annulee`, `motif_annulation`, `annulee_par`, `date_annulation`) qui
    laisse la vente et ses mouvements intacts et ajoute des mouvements
    correctifs.
    """
    reference = models.CharField(max_length=30, unique=True,
                                 verbose_name="Référence")
    # Jeton d'idempotence : deux soumissions du même formulaire ne peuvent pas
    # créer deux ventes. La contrainte `unique` est la barrière finale.
    jeton = models.CharField(max_length=64, unique=True, null=True, blank=True,
                             verbose_name="Jeton de soumission")
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL, null=True,
                                blank=True, related_name='ventes_externes',
                                verbose_name="Patient")
    acheteur_nom = models.CharField(max_length=150, verbose_name="Acheteur")
    taux = models.FloatField(default=0, verbose_name="Taux appliqué")
    total_cdf = models.FloatField(default=0, verbose_name="Total CDF")
    total_usd = models.FloatField(default=0, verbose_name="Total USD")
    devise_paiement = models.CharField(
        max_length=3, choices=(('CDF', 'CDF'), ('USD', 'USD')),
        default='CDF', verbose_name="Devise du paiement")
    montant_paye = models.FloatField(default=0, verbose_name="Montant payé")

    annulee = models.BooleanField(default=False, verbose_name="Annulée")
    date_annulation = models.DateTimeField(null=True, blank=True,
                                           verbose_name="Date d'annulation")
    annulee_par = models.ForeignKey('parametrage.CustomUser',
                                    on_delete=models.SET_NULL, null=True,
                                    blank=True, related_name='+',
                                    verbose_name="Annulée par")
    motif_annulation = models.CharField(max_length=250, blank=True, null=True,
                                        verbose_name="Motif d'annulation")

    class Meta:
        verbose_name = "Vente externe"
        verbose_name_plural = "Ventes externes"
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['sirccussal', 'created_at']),
            models.Index(fields=['patient']),
        ]

    def __str__(self):
        return f"{self.reference} — {self.acheteur_nom}"


class VenteExterneLigne(models.Model):
    """Une ligne de vente, avec sa copie stable des prix et du libellé."""
    vente = models.ForeignKey(VenteExterne, on_delete=models.CASCADE,
                              related_name='lignes', verbose_name="Vente")
    article = models.ForeignKey(Farticle, on_delete=models.SET_NULL, null=True,
                                blank=True, verbose_name="Article")
    emballage = models.ForeignKey(Femballage, on_delete=models.SET_NULL,
                                  null=True, blank=True,
                                  verbose_name="Emballage")
    designation = models.CharField(max_length=150, verbose_name="Désignation")
    quantite = models.FloatField(default=0, verbose_name="Quantité")
    prix_unitaire_cdf = models.FloatField(default=0, verbose_name="PU CDF")
    prix_unitaire_usd = models.FloatField(default=0, verbose_name="PU USD")
    sous_total_cdf = models.FloatField(default=0, verbose_name="Sous-total CDF")
    sous_total_usd = models.FloatField(default=0, verbose_name="Sous-total USD")
    # La sortie de stock correspondante : supprimer la vente ne supprime JAMAIS
    # un mouvement de stock (l'historique reste lisible).
    mouvement_sortie = models.ForeignKey(Fmvts, on_delete=models.SET_NULL,
                                         null=True, blank=True, related_name='+',
                                         verbose_name="Mouvement de sortie")

    class Meta:
        verbose_name = "Ligne de vente externe"
        verbose_name_plural = "Lignes de vente externe"
        ordering = ['id']

    def __str__(self):
        return f"{self.designation} x {self.quantite}"

# ===========================================================================
# FACTURATION CENTRALISÉE ET RÈGLES TARIFAIRES (MEDIFLOW)
# ===========================================================================
TYPES_REGLE_TARIFAIRE = (
    ('FACTURABLE', 'Facturable'),
    ('INCLUSE', 'Incluse'),
    ('GRATUITE', 'Gratuite'),
    ('PRISE_EN_CHARGE', 'Prise en charge'),
    ('CREDIT', 'Crédit autorisé'),
    ('PAIEMENT_DIFFERE', 'Paiement différé'),
)
STATUTS_FACTURE = (
    ('BROUILLON', 'Brouillon'),
    ('EN_ATTENTE_CAISSE', 'En attente de caisse'),
    ('PARTIELLEMENT_PAYEE', 'Partiellement payée'),
    ('PAYEE', 'Payée'),
    ('AUTORISEE', 'Autorisée'),
    ('ANNULEE', 'Annulée'),
)
MODES_PAIEMENT = (
    ('ESPECES', 'Espèces'),
    ('MOBILE_MONEY', 'Mobile money'),
    ('CARTE', 'Carte'),
    ('VIREMENT', 'Virement'),
    ('AUTRE', 'Autre'),
)


class RegleTarifaire(TimespantedModel):
    """Tarif par société, service et motif, avec période de validité."""
    service = models.ForeignKey(ServiceSoin, on_delete=models.SET_NULL,
                                null=True, blank=True, related_name='regles_tarifaires')
    motif = models.ForeignKey(MotifPassage, on_delete=models.SET_NULL,
                              null=True, blank=True, related_name='regles_tarifaires')
    type_traitement = models.ForeignKey(
        'TypeTraitement', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='regles_tarifaires', verbose_name="Type de traitement")
    type_regle = models.CharField(max_length=20, choices=TYPES_REGLE_TARIFAIRE,
                                  default='FACTURABLE')
    montant_usd = models.FloatField(default=0)
    montant_cdf = models.FloatField(default=0)
    devise = models.CharField(max_length=3, choices=(('USD', 'USD'), ('FC', 'FC')),
                              default='USD')
    date_debut = models.DateField(null=True, blank=True)
    date_fin = models.DateField(null=True, blank=True)
    actif = models.BooleanField(default=True)
    libelle = models.CharField(max_length=150, blank=True, null=True)

    class Meta:
        verbose_name = "Règle tarifaire"
        verbose_name_plural = "Règles tarifaires"
        ordering = ['service__designation', 'motif__designation', 'id']

    def __str__(self):
        return self.libelle or f"{self.service or 'Tous services'} / {self.motif or 'Tous motifs'} - {self.get_type_regle_display()}"


class Facture(TimespantedModel):
    """Facture d'une venue (Passage), distincte du journal Caisse."""
    reference = models.CharField(max_length=40, blank=True, null=True)
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL, null=True, related_name='factures')
    passage = models.ForeignKey(Passage, on_delete=models.SET_NULL, null=True, blank=True, related_name='factures')
    consultation = models.ForeignKey(Consultation, on_delete=models.SET_NULL, null=True, blank=True, related_name='factures')
    service = models.ForeignKey(ServiceSoin, on_delete=models.SET_NULL, null=True, blank=True)
    motif = models.ForeignKey(MotifPassage, on_delete=models.SET_NULL, null=True, blank=True)
    statut = models.CharField(max_length=24, choices=STATUTS_FACTURE, default='BROUILLON')
    devise = models.CharField(max_length=3, default='USD')
    total_usd = models.FloatField(default=0)
    total_cdf = models.FloatField(default=0)
    reste_usd = models.FloatField(default=0)
    reste_cdf = models.FloatField(default=0)
    observation = models.CharField(max_length=250, blank=True, null=True)

    class Meta:
        verbose_name = "Facture"
        verbose_name_plural = "Factures"
        ordering = ['-created_at', '-id']

    def __str__(self):
        return f"{self.reference or 'FACT-' + str(self.id)} - {self.patient.nom if self.patient else 'N/A'}"


class LigneFacture(models.Model):
    facture = models.ForeignKey(Facture, on_delete=models.CASCADE, related_name='lignes')
    regle = models.ForeignKey(RegleTarifaire, on_delete=models.SET_NULL, null=True, blank=True)
    designation = models.CharField(max_length=180)
    quantite = models.FloatField(default=1)
    prix_unitaire_usd = models.FloatField(default=0)
    prix_unitaire_cdf = models.FloatField(default=0)
    montant_usd = models.FloatField(default=0)
    montant_cdf = models.FloatField(default=0)
    type_regle = models.CharField(max_length=20, choices=TYPES_REGLE_TARIFAIRE, default='FACTURABLE')
    incluse = models.BooleanField(default=False)
    gratuite = models.BooleanField(default=False)
    incluse_forfait = models.BooleanField(default=False, verbose_name="Incluse dans un forfait")
    forfait_libelle = models.CharField(max_length=180, blank=True, null=True,
                                       verbose_name="Forfait de rattachement")

    class Meta:
        verbose_name = "Ligne de facture"
        verbose_name_plural = "Lignes de facture"


class Paiement(TimespantedModel):
    facture = models.ForeignKey(Facture, on_delete=models.CASCADE, related_name='paiements')
    montant_usd = models.FloatField(default=0)
    montant_cdf = models.FloatField(default=0)
    mode = models.CharField(max_length=20, choices=MODES_PAIEMENT, default='ESPECES')
    statut = models.CharField(max_length=16, choices=(
        ('EN_ATTENTE', 'En attente de confirmation'),
        ('CONFIRME', 'Confirmé'),
        ('ANNULE', 'Annulé'),
    ), default='CONFIRME')
    confirme_par = models.ForeignKey(
        CustomUser, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='paiements_confirmes')
    date_confirmation = models.DateTimeField(null=True, blank=True)
    date_paiement = models.DateTimeField(default=timezone.now)
    caissier = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True, related_name='paiements_factures')
    caisse = models.ForeignKey(Caisse, on_delete=models.SET_NULL, null=True, blank=True, related_name='paiements_factures')
    observation = models.CharField(max_length=250, blank=True, null=True)

    class Meta:
        verbose_name = "Paiement"
        verbose_name_plural = "Paiements"
        ordering = ['-date_paiement', '-id']


class AffectationPaiement(TimespantedModel):
    """Affectation explicite d'un paiement confirmé à une ligne de facture.

    Un paiement peut couvrir une ou plusieurs lignes (et donc plusieurs
    prestations/examens). Cette table permet de libérer uniquement les examens
    dont la ligne est réellement soldée, y compris en cas de paiement partiel.
    """
    paiement = models.ForeignKey(Paiement, on_delete=models.CASCADE,
                                 related_name='affectations')
    facture = models.ForeignKey(Facture, on_delete=models.CASCADE,
                                related_name='affectations_paiement')
    ligne = models.ForeignKey(LigneFacture, on_delete=models.CASCADE,
                              related_name='affectations_paiement')
    montant_usd = models.FloatField(default=0)
    montant_cdf = models.FloatField(default=0)

    class Meta:
        verbose_name = "Affectation de paiement"
        verbose_name_plural = "Affectations de paiement"
        ordering = ['id']


class PriseEnCharge(TimespantedModel):
    """Tiers payeur / autorisation financière rattachée à une facture ou venue."""
    facture = models.ForeignKey(Facture, on_delete=models.SET_NULL, null=True, blank=True, related_name='prises_en_charge')
    passage = models.ForeignKey(Passage, on_delete=models.SET_NULL, null=True, blank=True, related_name='prises_en_charge')
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL, null=True, blank=True)
    tiers = models.CharField(max_length=150, verbose_name="Tiers payeur / prise en charge")
    montant_couvert_usd = models.FloatField(default=0)
    montant_couvert_cdf = models.FloatField(default=0)
    reste_patient_usd = models.FloatField(default=0)
    reste_patient_cdf = models.FloatField(default=0)
    date_debut = models.DateField(null=True, blank=True)
    date_fin = models.DateField(null=True, blank=True)
    actif = models.BooleanField(default=True)
    auteur = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True, related_name='prises_en_charge_autorisees')
    observation = models.CharField(max_length=250, blank=True, null=True)

    class Meta:
        verbose_name = "Prise en charge"
        verbose_name_plural = "Prises en charge"
        ordering = ['-created_at', '-id']

class ParametreFacturationSociete(TimespantedModel):
    """Règles de facturation configurables par société / établissement."""
    societe = models.OneToOneField(
        'gestionstock.Societe', on_delete=models.CASCADE,
        related_name='parametre_facturation', null=True, blank=True)
    etablissement = models.ForeignKey(
        'parametrage.Flocation', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='parametres_facturation')
    facturation_active = models.BooleanField(default=True)
    moment_facturation = models.CharField(
        max_length=24, default='AVANT_TRIAGE',
        choices=(('AVANT_TRIAGE', 'Avant le triage'),
                 ('APRES_TRIAGE', 'Après le triage, avant affectation médicale'),
                 ('APRES_CONSULTATION', 'Après la consultation')))
    facturation_avant_triage = models.BooleanField(default=True)
    facturation_avant_consultation = models.BooleanField(default=True)
    facturation_apres_realisation = models.BooleanField(default=False)
    examen_avant_paiement = models.BooleanField(default=True)
    soins_avant_paiement = models.BooleanField(default=False)
    pharmacie_avant_paiement = models.BooleanField(default=False)
    actes_avant_paiement = models.BooleanField(default=False)
    paiement_partiel_autorise = models.BooleanField(default=True)
    exoneration_autorisee = models.BooleanField(default=True)
    conditions_liberation = models.CharField(
        max_length=24, default='PAIEMENT_COMPLET',
        choices=(('PAIEMENT_COMPLET', 'Paiement complet'),
                 ('PAIEMENT_PARTIEL', 'Paiement partiel autorisé'),
                 ('AUCUNE', 'Aucune condition')))
    services_factures = models.ManyToManyField(
        ServiceSoin, blank=True, related_name='parametres_facturation')
    services_exoneres = models.ManyToManyField(
        ServiceSoin, blank=True, related_name='parametres_exoneration')
    postes_validation = models.ManyToManyField(
        'parametrage.Flocation', blank=True,
        related_name='parametres_validation_facture')
    postes_annulation = models.ManyToManyField(
        'parametrage.Flocation', blank=True,
        related_name='parametres_annulation_facture')

    class Meta:
        verbose_name = "Paramètre de facturation société"
        verbose_name_plural = "Paramètres de facturation sociétés"

    def __str__(self):
        return "Facturation %s%s" % (
            self.societe or 'société inconnue',
            ' / ' + str(self.etablissement) if self.etablissement_id else '')

class CorrectionFacture(TimespantedModel):
    """Trace d'une correction de facture (avant/après)."""
    facture = models.ForeignKey(Facture, on_delete=models.CASCADE,
                                related_name='corrections')
    motif = models.CharField(max_length=250, blank=True, null=True)
    ancienne_valeur = models.JSONField(default=dict)
    nouvelle_valeur = models.JSONField(default=dict)
    auteur = models.ForeignKey(CustomUser, on_delete=models.SET_NULL,
                               null=True, blank=True, related_name='corrections_factures')

    class Meta:
        verbose_name = "Correction de facture"
        verbose_name_plural = "Corrections de factures"
        ordering = ['-created_at', '-id']

class PrestationFacturable(TimespantedModel):
    """Élément financier issu d'une venue, d'un examen, d'un soin ou produit."""
    SOURCES = (
        ('VENUE', 'Frais de venue'),
        ('EXAMEN', 'Examen'),
        ('ACTE', 'Acte médical'),
        ('SOIN', 'Soin'),
        ('CONSOMMATION', 'Consommation'),
        ('PHARMACIE', 'Pharmacie'),
    )
    STATUTS = (
        ('A_FACTURER', 'À facturer'),
        ('EN_ATTENTE_PAIEMENT', 'En attente de paiement'),
        ('AUTORISEE', 'Autorisée'),
        ('PAYEE', 'Payée'),
        ('ANNULEE', 'Annulée'),
    )
    source_type = models.CharField(max_length=16, choices=SOURCES, default='VENUE')
    source_id = models.CharField(max_length=80, blank=True, null=True)
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL, null=True, related_name='prestations_facturables')
    passage = models.ForeignKey(Passage, on_delete=models.SET_NULL, null=True, blank=True, related_name='prestations_facturables')
    consultation = models.ForeignKey(Consultation, on_delete=models.SET_NULL, null=True, blank=True, related_name='prestations_facturables')
    examen_effectue = models.ForeignKey(ExamEffectuez, on_delete=models.SET_NULL, null=True, blank=True, related_name='prestations_facturables')
    service_origine = models.ForeignKey(ServiceSoin, on_delete=models.SET_NULL, null=True, blank=True, related_name='prestations_origine')
    service_destination = models.ForeignKey(ServiceSoin, on_delete=models.SET_NULL, null=True, blank=True, related_name='prestations_destination')
    prescripteur = models.ForeignKey(Medecin, on_delete=models.SET_NULL, null=True, blank=True, related_name='prestations_prescrites')
    designation = models.CharField(max_length=180)
    quantite = models.FloatField(default=1)
    prix_unitaire_usd = models.FloatField(default=0)
    prix_unitaire_cdf = models.FloatField(default=0)
    montant_usd = models.FloatField(default=0)
    montant_cdf = models.FloatField(default=0)
    statut = models.CharField(max_length=24, choices=STATUTS, default='A_FACTURER')
    facture = models.ForeignKey(Facture, on_delete=models.SET_NULL, null=True, blank=True, related_name='prestations')
    ligne_facture = models.ForeignKey(LigneFacture, on_delete=models.SET_NULL, null=True, blank=True, related_name='prestations')
    forfait = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='consommations_incluses', verbose_name="Forfait / traitement")
    incluse_forfait = models.BooleanField(default=False, verbose_name="Incluse dans le forfait")
    inclus_forfait_par = models.ForeignKey('parametrage.CustomUser', on_delete=models.SET_NULL,
                                           null=True, blank=True, related_name='+',
                                           verbose_name="Inclusion décidée par")
    date_prestation = models.DateTimeField(default=timezone.now)
    observation = models.CharField(max_length=250, blank=True, null=True)

    class Meta:
        verbose_name = "Prestation facturable"
        verbose_name_plural = "Prestations facturables"
        ordering = ['-date_prestation', '-id']

    def __str__(self):
        return '%s — %s' % (self.get_source_type_display(), self.designation)
