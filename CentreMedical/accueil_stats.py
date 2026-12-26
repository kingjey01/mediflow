# -*- coding: utf-8 -*-
"""Statistiques de l'accueil (cartes du tableau de bord).

Extrait de la vue du tableau de bord pour être partagé, et CORRIGÉ pour refléter
les décisions et statuts réellement enregistrés par l'application.

Deux notions à ne pas confondre :

  * TEMPS RÉEL (les cartes) : l'état ACTUEL du patient. On ne retient que sa
    décision la plus récente, donc chaque patient n'est compté que dans une
    seule catégorie — la somme des cartes d'état est le nombre de patients.
  * HISTORIQUE (le comparatif mensuel) : ce qui a été ENREGISTRÉ pendant la
    période, mois courant contre mois précédent.

Les cartes d'état sont au nombre de QUATRE depuis l'ajout de « Patient en
sortie autorisée » (ambulatoire, observation, hospitalisation, sortie
autorisée), plus « Patients reçus » et « Patients en consultation » qui ne
dépendent pas d'une décision.

TÂCHE 99 — LES CARTES SUIVENT LE RÔLE DE LA SESSION OUVERTE :

  * MÉDECIN     : l'activité et les décisions du praticien CONNECTÉ, jamais
                  celles de l'établissement ;
  * SPÉCIALISTE : ses examens affectés (demandés, réalisés, patients à
                  examiner), selon `ExamEffectuez.specialiste` ;
  * AFFECTATION_IMAGERIE : son activité de répartition (examens du jour,
                  affectations du jour, historique, patients à affecter,
                  examens demandés / réalisés) ;
  * les autres  : le comportement d'origine (périmètre de la succursale).

Le rôle est lu sur le poste ACTIF, revalidé par `session_active` : une valeur
venue du frontend ne peut donc pas élargir le périmètre. La fiche praticien est
toujours retrouvée par `request.user`, jamais par un identifiant transmis.
"""

from datetime import datetime, timedelta

from django.db.models import Q
from django.utils import timezone

from gestionstock.models import Lot
from stock.contexts import session_active

from .models import (Patient, Consultation, Diagnostique, Medecin, Passage,
                     ExamEffectuez, filtrer_par_medecin_reference)

# ---------------------------------------------------------------------------
# Catégories de décision — codes EXPLICITES, jamais déduits.
# On n'écrit pas « ambulatoire = le patient n'est pas interné » : chaque
# catégorie liste les codes qui la composent.
#
# Le référentiel contient DEUX jeux de codes, tous deux présents dans les
# données : ceux hérités de l'ancien système (Ambulant, Hospitalisé, Libéré,
# Transféré) et ceux du référentiel actif (NON_INTERNER, INTERNER, LIBERER,
# TRANSFERER). Les deux sont comptés — sinon l'historique hérité disparaît.
# ---------------------------------------------------------------------------
CODES_AMBULATOIRE = ('Ambulant', 'NON_INTERNER')
CODES_OBSERVATION = ('EN_OBSERVATION',)
CODES_HOSPITALISATION = ('Hospitalisé', 'INTERNER')
CODES_TRANSFERE = ('Transféré', 'TRANSFERER')
CODES_LIBERE = ('Libéré', 'LIBERER')
# SORTIE AUTORISÉE : le patient quitte l'établissement, mais sur autorisation —
# il n'est donc PAS « libéré » au sens des codes précédents, et il formait
# jusqu'ici une catégorie invisible. Un seul code, et il vient du référentiel
# (`seed_decision_consultation`) : c'est la décision enregistrée par le médecin
# qui fait la statistique, jamais une déduction sur le statut du patient.
CODES_SORTIE_AUTORISEE = ('SORTIE_AUTORISE',)

# Statuts de consultation réels (models.statut_consultation).
STATUT_CONSULTATION_EN_COURS = 'EN_COURS'
STATUT_CONSULTATION_CLOTUREE = 'TERMINEE'

# Statuts réels d'une DEMANDE d'examen (models.STATUTS_DEMANDE_EXAMEN).
# `EN_COURS` n'est pas une demande close : elle reste du travail à faire, et
# c'est pourquoi « patients à examiner » couvre DEMANDE et EN_COURS.
STATUT_DEMANDE_EXAMEN_DEMANDE = 'DEMANDE'
STATUT_DEMANDE_EXAMEN_EN_COURS = 'EN_COURS'
STATUT_DEMANDE_EXAMEN_REALISE = 'REALISE'

# Postes qui reçoivent leurs propres cartes (tâche 99, §1 et §2). Ce sont les
# CODES de `Flocation.location`, comparés au poste ACTIF revalidé.
POSTE_MEDECIN = 'MEDECIN'
POSTE_PHARMACIE = 'PHARMACIE'
POSTE_SPECIALISTE = 'SPECIALISTE'
POSTE_AFFECTATION_IMAGERIE = 'AFFECTATION_IMAGERIE'


def filtre_succursale(request):
    """Filtre `sirccussal` des statistiques, selon la succursale de l'utilisateur.

    Les cartes de l'accueil étaient GLOBALES : chaque succursale comptait les
    patients hospitalisés de TOUTES les autres. Seuls « total patients » et
    « médecins » étaient cloisonnés — d'où des chiffres incohérents entre eux.

    Un compte SANS succursale (administration) ne reçoit aucun filtre : il n'y a
    pas de périmètre à lui imposer, et lui renvoyer `.none()` — ce que fait le
    gestionnaire `for_user_sirccussal` — afficherait des zéros partout.

    `Patient`, `Consultation` et `Diagnostique` portent tous les trois la clé
    `sirccussal` : un seul dictionnaire de filtres suffit donc pour toute
    l'application.
    """
    surcu = getattr(request.user, 'surcu', None)
    return {'sirccussal': surcu} if surcu else {}


def etats_actuels_par_patient_id(filtre=None):
    """{patient_id: code de décision} — la décision la PLUS RÉCENTE de chacun.

    C'est l'état actuel du patient : un patient soigné en ambulatoire puis
    hospitalisé n'apparaît qu'une fois, en hospitalisation. Une seule requête
    (DISTINCT ON côté PostgreSQL).
    """
    lignes = (Diagnostique.objects
              .filter(**dict(filtre or {}))
              .filter(patient__isnull=False, decision__isnull=False)
              .order_by('patient_id', '-created_at', '-id')
              .values_list('patient_id', 'decision__code'))
    # Déduplication portable (SQLite ne supporte pas DISTINCT ON).
    resultat = {}
    for patient_id, code in lignes:
        if patient_id not in resultat:
            resultat[patient_id] = code
    return resultat


def etats_actuels_par_patient(filtre=None):
    """{code de décision: nombre de patients} — sur l'état ACTUEL de chacun."""
    comptes = {}
    for code in etats_actuels_par_patient_id(filtre).values():
        comptes[code] = comptes.get(code, 0) + 1
    return comptes


def _compter_codes(codes, comptes):
    """Total des patients dont l'état actuel appartient à ces codes."""
    return sum(n for code, n in comptes.items() if code in codes)


def _patients_du_mois(codes, annee, mois, filtre=None):
    """Patients DISTINCTS dont la décision a été enregistrée ce mois-là."""
    return (Diagnostique.objects
            .filter(**dict(filtre or {}))
            .filter(decision__code__in=list(codes),
                    created_at__year=annee, created_at__month=mois,
                    patient__isnull=False)
            .values('patient_id').distinct().count())


def etats_actuels_du_medecin(user_id, filtre=None):
    """{patient_id: code} des patients dont la décision la plus récente est
    celle de CE compte.

    DEUX TEMPS, ET DANS CET ORDRE :

      1. on choisit, pour chaque patient, sa décision la PLUS RÉCENTE — la même
         règle que `etats_actuels_par_patient_id`. Une décision remplacée depuis
         par un confrère n'est donc jamais présentée comme l'état du dossier ;
      2. on ne garde que celles dont l'AUTEUR est `user_id` — c'est `Diagnostique
         .user`, renseigné à l'enregistrement avec l'utilisateur authentifié.

    Le second temps est ce qui rattache la statistique au médecin connecté sans
    accepter un identifiant de la requête HTTP. Il rend aussi « encore
    pertinente selon le statut actuel du dossier » vrai pour l'observation : une
    décision d'observation remplacée par une hospitalisation ne compte plus.
    """
    lignes = (Diagnostique.objects
              .filter(**dict(filtre or {}))
              .filter(patient__isnull=False, decision__isnull=False)
              .order_by('patient_id', '-created_at', '-id')
              .values_list('patient_id', 'decision__code', 'user_id'))
    resultat = {}
    vus = set()
    for patient_id, code, auteur in lignes:
        if patient_id in vus:
            continue
        vus.add(patient_id)
        if auteur == user_id:
            resultat[patient_id] = code
    return resultat


def examens_du_specialiste(medecin):
    """Les demandes d'examen confiées à ce praticien.

    SOURCE UNIQUE du périmètre des cartes ET de leur fenêtre de détail : les
    deux lectures appellent cette fonction, elles ne peuvent donc pas diverger.

    La relation est celle qui existe déjà — `ExamEffectuez.specialiste`, la
    fiche du praticien à qui l'affectateur a confié la demande. On ne passe pas
    par `ExamEffectuez.user` : le prescripteur et le responsable sont deux
    personnes différentes dès qu'un médecin demande un examen qu'un confrère
    réalise (§2 de la tâche).
    """
    if medecin is None:
        return ExamEffectuez.objects.none()
    return ExamEffectuez.objects.filter(specialiste=medecin)


def _medecin_connecte(request):
    """La fiche praticien du compte authentifié, ou None.

    Même règle que `CentreMedical.views._medecin_connecte` : la liaison passe
    par `Medecin.user`. Un compte sans fiche n'a pas de statistiques médicales
    personnelles.
    """
    if not getattr(request.user, 'is_authenticated', False):
        return None
    return Medecin.objects.filter(user_id=request.user.id).first()


def _contexte_accueil_etablissement(request, context):
    """Ajoute au contexte les statistiques des cartes et du comparatif mensuel."""
    if not request.user.is_authenticated:
        return context

    maintenant = datetime.now()
    current_year, current_month = maintenant.year, maintenant.month
    if current_month == 1:
        prev_month, prev_year = 12, current_year - 1
    else:
        prev_month, prev_year = current_month - 1, current_year

    # PÉRIMÈTRE : la succursale de l'utilisateur, appliquée à TOUTES les
    # requêtes de statistiques (voir `filtre_succursale`).
    filtre = filtre_succursale(request)

    # --- Cartes : état ACTUEL des patients (temps réel) --------------------
    comptes = etats_actuels_par_patient(filtre)

    # Patients reçus : nombre de patients enregistrés dans la succursale.
    context['malade'] = Patient.objects.filter(**filtre).count()

    # Patients en consultation : consultations actuellement en cours.
    context['en_consultation'] = (Consultation.objects
                                  .filter(**filtre)
                                  .filter(statut=STATUT_CONSULTATION_EN_COURS,
                                          patient__isnull=False)
                                  .values('patient_id').distinct().count())

    context['ambulatoire'] = _compter_codes(CODES_AMBULATOIRE, comptes)
    context['observation'] = _compter_codes(CODES_OBSERVATION, comptes)
    context['hospitalisation'] = _compter_codes(CODES_HOSPITALISATION, comptes)
    # Sortie autorisée : état ACTUEL, comme les trois cartes ci-dessus. Le
    # patient dont la dernière décision est SORTIE_AUTORISE n'est compté QUE là
    # — une seule catégorie par patient, donc la somme des cartes reste le
    # nombre de patients.
    context['sortie_autorisee'] = _compter_codes(CODES_SORTIE_AUTORISEE, comptes)
    # Conservés pour le comparatif, avec la même règle de codes.
    context['transfer'] = _compter_codes(CODES_TRANSFERE, comptes)
    context['libere'] = _compter_codes(CODES_LIBERE, comptes)

    # --- Comparatif mensuel : ce qui a été ENREGISTRÉ pendant la période ---
    def variation(v_mois, v_prev):
        if v_prev == 0:
            return 100 if v_mois > 0 else 0
        return round(((v_mois - v_prev) / v_prev) * 100, 1)

    def renseigner(nom, fonction, codes=None):
        if codes:
            v_mois = fonction(codes, current_year, current_month, filtre)
            v_prev = fonction(codes, prev_year, prev_month, filtre)
        else:
            v_mois = fonction(current_year, current_month, filtre)
            v_prev = fonction(prev_year, prev_month, filtre)
        context[nom + '_mois'] = v_mois
        context[nom + '_prev'] = v_prev
        context[nom + '_variation'] = variation(v_mois, v_prev)

    renseigner('malade', lambda a, m, f: Patient.objects.filter(
        **f).filter(created_at__year=a, created_at__month=m).count())

    renseigner('en_consultation', lambda a, m, f: Consultation.objects.filter(
        **f).filter(created_at__year=a, created_at__month=m, patient__isnull=False
    ).values('patient_id').distinct().count())

    renseigner('ambulatoire', _patients_du_mois, CODES_AMBULATOIRE)
    renseigner('observation', _patients_du_mois, CODES_OBSERVATION)
    renseigner('hospitalisation', _patients_du_mois, CODES_HOSPITALISATION)
    renseigner('sortie_autorisee', _patients_du_mois, CODES_SORTIE_AUTORISEE)
    renseigner('transfer', _patients_du_mois, CODES_TRANSFERE)
    renseigner('libere', _patients_du_mois, CODES_LIBERE)

    # --- Libellés des mois (français si disponible) ------------------------
    try:
        import locale
        locale.setlocale(locale.LC_TIME, 'fr_FR.UTF-8')
    except Exception:
        pass
    context['mois_courant'] = maintenant.strftime('%B %Y')
    context['mois_precedent'] = datetime(prev_year, prev_month, 1).strftime('%B %Y')

    # --- Statistiques médicales supplémentaires pour les rapports PDF ------
    # Même périmètre que les cartes : une seule règle pour tout l'écran. Les
    # `for_user_sirccussal` d'origine sont remplacés, car ils renvoient `.none()`
    # à un compte SANS succursale — l'administration voyait alors zéro partout,
    # alors que les cartes, elles, comptaient tout.
    context['total_patients'] = Patient.objects.filter(**filtre).count()
    context['patients_ce_mois'] = Patient.objects.filter(**filtre).filter(
        created_at__year=current_year,
        created_at__month=current_month
    ).count()
    context['total_consultations'] = Consultation.objects.filter(**filtre).count()
    context['consultations_aujourdhui'] = Consultation.objects.filter(**filtre).filter(
        created_at__date=datetime.now().date()
    ).count()
    context['total_medecins'] = Medecin.objects.filter(**filtre).count()
    context['medecins_actifs'] = Medecin.objects.filter(**filtre).filter(statue=True).count()

    # Le gabarit choisit son jeu de cartes sur cette clé, et sur elle seule.
    context['profil_stats'] = 'ETABLISSEMENT'

    return context


def passages_du_jour_du_medecin(request, medecin):
    """Les VENUES du jour réellement prises en charge par CE médecin.

    SOURCE UNIQUE de la carte « Total consultation du jour » (tâche 123, §2) et
    de la liste ouverte à son clic : le chiffre affiché et le détail ne peuvent
    pas diverger.

    ON COMPTE DES PASSAGES, ET EUX SEULS. Additionner « nouvelles
    consultations » et « passages » compterait deux fois le patient reçu pour
    la première fois : sa consultation ET sa première venue. Chaque venue est
    UNE ligne de `Passage`, qu'elle ouvre un épisode ou qu'elle s'y rattache —
    c'est exactement la distinction que la carte doit enfin montrer.

    « PRIS EN CHARGE » = `Passage.medecin` désigne ce praticien à cette venue.
    C'est le fait que l'application enregistre réellement : c'est déjà lui que
    lit `Consultation.medecin_du_jour` pour savoir qui suit le patient. Un
    passage affecté à une infirmière seule n'est donc pas compté, et un dossier
    réorienté reste attribué au médecin qui a REELLEMENT reçu la venue.

    `date_arrivee` est la date de la VENUE, et non `created_at` : une saisie
    faite après minuit pour un patient arrivé la veille ne doit pas basculer
    dans le total du jour.

    Le périmètre de succursale est le même que celui des autres cartes
    (`filtre_succursale`) : aucun élargissement n'est introduit ici.
    """
    if medecin is None:
        return Passage.objects.none()
    return (Passage.objects
            .filter(**filtre_succursale(request),
                    medecin_id=medecin.id,
                    date_arrivee=timezone.localdate()))


def _contexte_accueil_medecin(request, context, medecin):
    """Cartes du MÉDECIN CONNECTÉ : son activité du jour, ses décisions.

    DISTINGUER ACTIVITÉ DU JOUR ET SITUATION ACTUELLE (§1, « Règle de
    filtrage ») :

      * « du jour » compte les consultations CRÉÉES aujourd'hui, quel que soit
        leur statut — une consultation clôturée dans la journée reste dans
        l'activité du jour ;
      * « en cours » et « clôturées » décrivent l'état ACTUEL de son suivi : un
        dossier clôturé n'est plus « en cours », mais il n'a pas disparu pour
        autant.

    « Ses consultations » se lisent avec la règle du projet,
    `filtrer_par_medecin_reference` (dernier passage portant un médecin, repli
    sur l'affectation de l'épisode) — la même que l'écran « Consultations en
    cours ». Aucune seconde définition du médecin responsable n'est écrite ici.
    """
    filtre = filtre_succursale(request)
    consultations = filtrer_par_medecin_reference(
        Consultation.objects.filter(**filtre), medecin.id)
    # MÊME critère que la liste classique du médecin : une consultation en
    # attente de facture/triage n'est pas comptée comme disponible.
    try:
        from .facturation import consultation_prete_pour_destination
        consultations_prefetch = consultations.prefetch_related('passages__factures')
        bloquees = [c.id for c in consultations_prefetch
                    if not consultation_prete_pour_destination(c)]
        if bloquees:
            consultations = consultations.exclude(id__in=bloquees)
    except Exception:
        pass

    context['consultations_du_jour'] = consultations.filter(
        created_at__date=timezone.localdate()).count()
    # « TOTAL CONSULTATION DU JOUR » (tâche 123, §2) : les VENUES du jour,
    # nouvelles ou rattachées à une consultation existante. La carte
    # « Nouvelle consultation du jour » ci-dessus ne change pas : elle garde sa
    # définition (consultations CRÉÉES aujourd'hui), et les deux se complètent.
    context['total_consultations_du_jour'] = (
        passages_du_jour_du_medecin(request, medecin)
        .values('id').distinct().count())
    context['consultations_en_cours'] = consultations.filter(
        statut=STATUT_CONSULTATION_EN_COURS).count()
    context['consultations_cloturees'] = consultations.filter(
        statut=STATUT_CONSULTATION_CLOTUREE).count()

    comptes = {}
    for code in etats_actuels_du_medecin(request.user.id, filtre).values():
        comptes[code] = comptes.get(code, 0) + 1

    context['ambulatoire'] = _compter_codes(CODES_AMBULATOIRE, comptes)
    context['observation'] = _compter_codes(CODES_OBSERVATION, comptes)
    context['hospitalisation'] = _compter_codes(CODES_HOSPITALISATION, comptes)
    context['sortie_autorisee'] = _compter_codes(CODES_SORTIE_AUTORISEE, comptes)

    context['profil_stats'] = POSTE_MEDECIN
    return context


def _contexte_accueil_specialiste(request, context, medecin):
    """Cartes du MÉDECIN SPÉCIALISTE : ses examens, et non ses décisions.

    TROIS SITUATIONS, TROIS COMPTEURS SÉPARÉS (§2) :
      * « du jour »    : les demandes qui lui ont été confiées aujourd'hui ;
      * « demandées »  : celles qui restent au statut DEMANDE ;
      * « réalisées »  : celles réellement passées à REALISE.
    « Patients à examiner » compte des PATIENTS distincts dont la demande est
    encore DEMANDE ou EN_COURS — un patient qui a trois examens reste UN patient.

    LA DATE D'AFFECTATION PORTE L'ACTIVITÉ DU JOUR, avec repli sur la date de
    demande pour les lignes antérieures à l'affectation (tâche 97) : la fiche
    `specialiste` peut avoir été posée sans `date_affectation` sur d'anciennes
    données, et les écarter les ferait disparaître de l'accueil.
    """
    base = examens_du_specialiste(medecin)
    aujourdhui = timezone.localdate()

    context['examens_du_jour'] = base.filter(
        Q(date_affectation__date=aujourdhui)
        | Q(date_affectation__isnull=True, created_at__date=aujourdhui)
    ).count()
    context['examens_demandes'] = base.filter(
        statut=STATUT_DEMANDE_EXAMEN_DEMANDE).count()
    context['examens_realises'] = base.filter(
        statut=STATUT_DEMANDE_EXAMEN_REALISE).count()
    context['patients_a_examiner'] = (base
        .filter(statut__in=(STATUT_DEMANDE_EXAMEN_DEMANDE,
                            STATUT_DEMANDE_EXAMEN_EN_COURS),
                patient__isnull=False)
        .values('patient_id').distinct().count())

    context['profil_stats'] = POSTE_SPECIALISTE
    return context


def _contexte_accueil_affectation_imagerie(request, context):
    """Cartes du POSTE AFFECTATION IMAGERIE (tâche 100, §3).

    TROIS GRANDEURS, JAMAIS CONFONDUES :
      * une AFFECTATION est l'attribution d'UNE LIGNE d'examen à un spécialiste
        (`ExamEffectuez.specialiste`, datée par `date_affectation`) ;
      * un GROUPE DE DEMANDES est l'ensemble des lignes d'un même `code` ;
      * un PATIENT est un dossier distinct.
    « Affectations du jour » compte donc des lignes affectées aujourd'hui — pas
    des patients, pas des demandes — et « Patients à affecter » des patients
    distincts dont au moins un examen attend encore un spécialiste.

    Le PÉRIMÈTRE est celui de l'affectateur, `_demandes_imagerie` : la société,
    famille Imagerie. Le comptage des patients et des groupes réutilise les
    helpers de `views.py` — une seule définition, deux écrans.
    """
    from .views import (_compter_patients, _demandes_imagerie)

    base = _demandes_imagerie(request.user)
    aujourdhui = timezone.localdate()

    context['examens_du_jour'] = base.filter(
        created_at__date=aujourdhui).count()
    context['affectations_du_jour'] = base.filter(
        specialiste__isnull=False, date_affectation__date=aujourdhui).count()
    # HISTORIQUE = TOTAL des affectations existantes, journée comprise : la
    # tâche demande « le total des affectations existantes dans le périmètre ».
    context['historique_affectations'] = base.filter(
        specialiste__isnull=False).count()
    context['patients_a_affecter'] = _compter_patients(
        base.filter(specialiste__isnull=True))
    context['examens_demandes'] = base.filter(statut='DEMANDE').count()
    context['examens_realises'] = base.filter(statut='REALISE').count()
    # PATIENTS EXTERNES = demandes marquées `origine='EXTERNE'` (tâche 157).
    # LE MARQUEUR EST L'ORIGINE, PAS L'ABSENCE DE CONSULTATION : la liste
    # ouverte au clic (`get_stat_data`) filtre déjà sur cette valeur, et une
    # demande INTERNE sans consultation ne doit pas gonfler le chiffre. Le
    # compteur et sa liste ne peuvent donc plus diverger.
    context['patients_externes'] = (base
        .filter(origine='EXTERNE', patient__isnull=False)
        .values('patient_id').distinct().count())

    # VUE FINANCIÈRE : même calcul que le rapport de service, sur la période
    # demandée par l'écran (mois courant par défaut). Aucun second calcul.
    from .service_reports import _filtres, construire_contexte
    context['finance_imagerie'] = construire_contexte(
        request.user, 'IMAGERIE', _filtres(request))

    context['profil_stats'] = POSTE_AFFECTATION_IMAGERIE
    return context


def _contexte_accueil_pharmacie(request, context):
    """Cartes de l'accueil pour le poste PHARMACIE (tâche 131).

    MÊME MÉCANISME QUE LES AUTRES PROFILS : `contexte_accueil` choisit le jeu de
    cartes selon le poste ACTIF, et `stats_accueil.html` inclut le gabarit
    correspondant. Aucune page d'accueil parallèle, aucun second tableau de
    bord : les indicateurs développés en tâche 128 sont réutilisés ici, avec
    les mêmes fonctions (`pharmacie_stats`), donc le chiffre affiché et sa
    liste détaillée ne peuvent pas diverger.

    Tous les périmètres (succursale, société) sont appliqués par
    `pharmacie_stats` à partir de `request.user`.
    """
    from .pharmacie_stats import contexte_tableau_bord

    context.update(contexte_tableau_bord(request.user))
    context['profil_stats'] = POSTE_PHARMACIE

    # TÂCHE 147 — ALERTES DE PÉREMPTION PAR LOT (tâche 147, §6).
    # Elles se calculent sur la quantité RÉELLEMENT disponible de chaque lot,
    # jamais sur la date du produit global ni sur les entrées historiques.
    aujourdhui = timezone.localdate()
    lots = (Lot.objects.filter(quantite_disponible__gt=0)
            .select_related('article', 'emballage', 'sirccussal'))
    if getattr(request.user, 'surcu_id', None):
        # MÊME PÉRIMÈTRE QUE LA LISTE DES LOTS : les succursales accessibles
        # au compte, pas seulement son agence d'affectation.
        from parametrage.models import succursales_accessibles
        lots = lots.filter(
            Q(sirccussal__in=succursales_accessibles(request.user))
            | Q(sirccussal__isnull=True))
    context['alertes_peremption'] = list(
        lots.filter(date_expiration__gte=aujourdhui,
                    date_expiration__lte=aujourdhui + timedelta(days=5))
        .order_by('date_expiration')[:100])
    context['produits_perimes'] = list(
        lots.filter(date_expiration__lt=aujourdhui)
        .order_by('date_expiration')[:100])
    return context


def _contexte_accueil_reception(request, context):
    # La réception CONSERVE son tableau de bord d'établissement : on l'enrichit
    # de ses indicateurs propres, on ne le remplace pas.
    _contexte_accueil_etablissement(request, context)
    from .service_dashboards import reception_stats
    context.update(reception_stats(request.user))
    context['profil_stats'] = 'RECEPTION'
    return context


def _contexte_accueil_triage(request, context):
    from .service_dashboards import triage_stats
    context.update(triage_stats(request.user))
    context['profil_stats'] = 'TRIAGE'
    return context


def _contexte_accueil_pec(request, context):
    from .service_dashboards import pec_stats
    context.update(pec_stats(request.user))
    context['profil_stats'] = 'PEC'
    return context


def contexte_accueil(request, context):
    """Ajoute les statistiques d'Accueil adaptées au RÔLE de la session.

    LE POSTE ACTIF DÉCIDE, comme partout dans le projet : `session_active`
    revalide le code contre les affectations réelles du compte, si bien qu'une
    valeur de session forgée ne peut pas ouvrir un autre périmètre. La fiche
    praticien est ensuite retrouvée par `request.user` — jamais par un
    identifiant reçu du frontend.

    Repli VOLONTAIRE sur le périmètre de l'établissement quand la session est
    MÉDECIN ou SPÉCIALISTE mais qu'aucune fiche praticien n'est rattachée au
    compte : un tableau de bord vide masquerait un défaut de configuration, au
    lieu de le montrer.
    """
    if not request.user.is_authenticated:
        return context

    poste = session_active(request)
    medecin = _medecin_connecte(request)

    # L'AFFECTATEUR n'a pas besoin de fiche praticien : il répartit du travail,
    # il ne l'exécute pas. Son périmètre est celui des demandes d'imagerie de sa
    # société, déjà porté par `_demandes_imagerie`.
    # Le poste IMAGERIE (réception externe) voit les mêmes cartes que
    # l'affectateur : le tableau de bord d'établissement n'y a plus de sens.
    if poste in (POSTE_AFFECTATION_IMAGERIE, 'IMAGERIE'):
        return _contexte_accueil_affectation_imagerie(request, context)
    # TÂCHE 131 — LA PHARMACIE A SON ACCUEIL DANS LA PAGE COMMUNE.
    # Le poste ACTIF décide, comme pour les autres profils : un utilisateur
    # multi-rôles qui ouvre une session MÉDECIN garde l'accueil médecin.
    if poste == POSTE_PHARMACIE:
        return _contexte_accueil_pharmacie(request, context)
    # TÂCHE 159 — LE LABORATOIRE A SON PROPRE TABLEAU DE BORD DANS L'ACCUEIL.
    # Il ne reprend pas les cartes de la réception : l'accueil du poste est le
    # tableau de bord Laboratoire, et c'est l'unique onglet de statistiques.
    if poste == 'LABORATOIRE':
        from .labo_stats import construire_labo_stats
        context.update(construire_labo_stats(request))
        context['profil_stats'] = 'LABORATOIRE'
        return context
    if poste == POSTE_MEDECIN:
        if medecin is None:
            # Jamais les statistiques de la réception pour un compte MÉDECIN
            # sans fiche praticien : dashboard médical vide et signaleur.
            for cle in ('consultations_du_jour', 'total_consultations_du_jour',
                        'consultations_en_cours', 'consultations_cloturees',
                        'sortie_autorisee', 'hospitalisation', 'observation',
                        'ambulatoire'):
                context[cle] = 0
            context['medecin_absent'] = True
            context['profil_stats'] = POSTE_MEDECIN
            return context
        return _contexte_accueil_medecin(request, context, medecin)
    if poste == POSTE_SPECIALISTE:
        if medecin is None:
            for cle in ('examens_du_jour', 'examens_demandes',
                        'examens_realises', 'patients_a_examiner'):
                context[cle] = 0
            context['medecin_absent'] = True
            context['profil_stats'] = POSTE_SPECIALISTE
            return context
        return _contexte_accueil_specialiste(request, context, medecin)
    if poste == 'RECEPTION':
        return _contexte_accueil_reception(request, context)
    if poste == 'AFFECTATION':
        # TRIAGE : le poste AFFECTATION est le poste de triage/orientation.
        return _contexte_accueil_triage(request, context)
    if poste == 'INFIRMIER':
        return _contexte_accueil_pec(request, context)
    return _contexte_accueil_etablissement(request, context)
