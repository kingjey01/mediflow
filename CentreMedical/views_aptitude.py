# -*- coding: utf-8 -*-
"""Fiche d'aptitude physique — médecine du travail (tâche 117).

CE MODULE NE CRÉE PAS UN SECOND SYSTÈME DE CONSULTATION. Il ajoute une FICHE
complémentaire à la `Consultation` existante :

  * l'identité vient de `Patient`, jamais de la fiche ;
  * les constantes viennent de la VENUE (`Passage`) et de `MesureSignesVitaux` ;
  * les antécédents historiques viennent des exécutions de l'étape
    « Antécédents » ; la fiche ne garde que la sélection de CETTE consultation,
    dans le MÊME catalogue d'options ;
  * les examens viennent de `ExamEffectuez`/`ResultatPatient` via
    `_demandes_examen_consultation` — aucun résultat n'est recopié ;
  * la validation est celle de la consultation (`_cloturer_consultation`).

Le service `APTITUDE_PHYSIQUE` identifie la consultation ; il peut être porté
par l'épisode ou par la venue, car un patient déjà suivi pour un autre motif
reçoit une VENUE, pas une nouvelle consultation.
"""
import json
from datetime import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache

from parametrage.models import filtrer_par_societe, succursales_accessibles

from .models import (APTITUDES, APTITUDES_CODES, AntecedentPatient,
                     CertificatAptitude, Consultation, ConsultationEtape,
                     ConsultationEtapeValeur, EPI, EtapeChamp,
                     FicheAptitudePhysique, MesureSignesVitaux,
                     ModificationFicheAptitude, RisqueProfessionnel,
                     est_medecin_superviseur, filtrer_par_medecin_reference)
from .views import (CODE_SERVICE_APTITUDE, CODE_SERVICE_CONSULTATION_TRAVAIL,
                    _age_texte,
                    _antecedents_du_patient, _demandes_examen_consultation,
                    _medecin_connecte, _passage_du_jour, _refus_si_cloturee,
                    _refus_si_hors_societe, _refus_si_pas_medecin,
                    _serialiser_antecedent_patient)
from .views_suivi import constantes_du_passage


CODE_MOTIF_AUTRE = 'APT_AUTRE'

# Champs journalisés par section (tâche 132). Les relations many-to-many
# (risques, EPI, antécédents) sont comparées séparément, par leur LIBELLÉ :
# l'identifiant d'une option peut changer d'une succursale à l'autre.
CHAMPS_PAR_SECTION = {
    '1': ['employeur', 'departement', 'poste'],
    '2': ['taches_principales', 'autres_risques', 'autres_epi',
          'contraintes_physiques', 'contraintes_posturales',
          'expositions_risques', 'contraintes_environnementales',
          'difficultes_travail', 'poste_observations'],
    '3': ['antecedents_precisions', 'traitements_en_cours',
          'antecedents_professionnels', 'antecedents_renseignes',
          'anamnese_histoire', 'anamnese_evolution', 'anamnese_complementaire'],
    '4': ['etat_general_normal', 'cardiovasculaire_normal',
          'respiratoire_normal', 'locomoteur_normal', 'neurologique_normal',
          'orl_audition_normal', 'vision_od', 'vision_og',
          'observations_cliniques', 'evaluation_fonctionnelle'],
    '5': ['resultats_interpretation', 'examens_renseignes'],
    '6': ['elements_medicaux', 'compatibilite_poste', 'conclusion_medicale',
          'aptitude', 'restrictions', 'recommandations', 'date_reevaluation',
          'decision_travail', 'date_debut_repos', 'date_fin_repos',
          'date_reprise', 'recommandations_professionnelles'],
    '7': ['documents_produits', 'consignes_suivi', 'date_prochain_controle',
          'orientation_suivi', 'suivi_observations'],
}

# Libellés lisibles du journal des corrections. Les clés absentes s'affichent
# telles quelles : mieux vaut un nom technique qu'une ligne muette.
LIBELLES_CHAMPS = {
    'employeur': 'Employeur', 'departement': 'Département', 'poste': 'Poste',
    'taches_principales': 'Tâches principales',
    'autres_risques': 'Autres risques', 'autres_epi': 'Autres EPI',
    'risques': 'Risques', 'epi': 'EPI', 'antecedents': 'Antécédents',
    'antecedents_precisions': 'Antécédents / précisions',
    'traitements_en_cours': 'Traitements en cours',
    'antecedents_professionnels': 'Antécédents professionnels',
    'antecedents_renseignes': 'Section antécédents renseignée',
    'etat_general_normal': 'État général',
    'cardiovasculaire_normal': 'Cardiovasculaire',
    'respiratoire_normal': 'Respiratoire',
    'locomoteur_normal': 'Locomoteur',
    'neurologique_normal': 'Neurologique',
    'orl_audition_normal': 'ORL / audition',
    'vision_od': 'Vision OD', 'vision_og': 'Vision OG',
    'observations_cliniques': 'Observations cliniques',
    'resultats_interpretation': 'Résultats / interprétation',
    'examens_renseignes': 'Section examens renseignée',
    'elements_medicaux': 'Éléments médicaux',
    'compatibilite_poste': 'Compatibilité avec le poste',
    'conclusion_medicale': 'Conclusion médicale', 'aptitude': 'Aptitude',
    'restrictions': 'Restrictions', 'recommandations': 'Recommandations',
    'date_reevaluation': 'Date de réévaluation',
    'motif_precision': 'Motif — précision',
}
CHAMPS_TRINTAIRES = frozenset([
    'etat_general_normal', 'cardiovasculaire_normal', 'respiratoire_normal',
    'locomoteur_normal', 'neurologique_normal', 'orl_audition_normal',
])
CHAMPS_BOOLEENS = frozenset(['antecedents_renseignes', 'examens_renseignes'])


def _valeur_affichable(nom, valeur):
    """Une valeur du journal, lisible à l'écran."""
    if nom in CHAMPS_TRINTAIRES:
        if valeur is True:
            return 'Normal'
        if valeur is False:
            return 'Anormal'
        return '—'
    if nom in CHAMPS_BOOLEENS:
        return 'Oui' if valeur else 'Non'
    if isinstance(valeur, (list, tuple)):
        return ', '.join(str(v) for v in valeur) or '—'
    if valeur in (None, ''):
        return '—'
    return valeur


# ---------------------------------------------------------------------------
# Périmètre et permissions
# ---------------------------------------------------------------------------

def _passage_aptitude(consultation):
    """La VENUE qui porte le service d'aptitude, sinon la venue du jour.

    On privilégie un passage explicitement rattaché à la médecine du travail :
    c'est lui qui porte le motif (Embauche, Périodique…) et les constantes du
    jour. À défaut, la dernière venue de l'épisode reste la meilleure lecture.
    """
    if consultation is None:
        return None
    passages = list(consultation.passages
                    .select_related('motif', 'service_soin', 'medecin', 'infirmiere')
                    .order_by('-date_arrivee', '-id'))
    from .classification_services import est_medecine_travail
    for passage in passages:
        if passage.service_soin_id and passage.service_soin_id and                 est_medecine_travail(consultation):
            from .classification_services import classer_service
            if classer_service(passage.service_soin):
                return passage
    jour = _passage_du_jour(consultation)
    if jour is not None:
        return jour
    return passages[0] if passages else None


def _est_aptitude(consultation, passage):
    """Le service d'aptitude est-il porté par l'épisode ou par la venue ?"""
    from .classification_services import classer_service
    return bool(
        (consultation.service_soin_id
         and classer_service(consultation.service_soin) == 'APTITUDE')
        or (passage and passage.service_soin_id
            and classer_service(passage.service_soin) == 'APTITUDE'))


def _parcours_filtre(request):
    """Paramètre `parcours` de l'interface Médecine du travail.

    `aptitude`, `travail`, ou chaîne vide pour la vue globale. Toute autre
    valeur est ignorée : elle ne peut ni élargir ni restreindre le périmètre.
    """
    valeur = (request.GET.get('parcours') or '').strip().lower()
    return valeur if valeur in ('aptitude', 'travail') else ''


def _parcours_fiche(consultation, passage):
    """« APTITUDE », « TRAVAIL » ou None — le service porté par l'épisode ou
    par la venue, sans jamais deviner."""
    from .classification_services import classer_service
    classes = set()
    if consultation is not None and consultation.service_soin_id:
        classes.add(classer_service(consultation.service_soin))
    if passage is not None and passage.service_soin_id:
        classes.add(classer_service(passage.service_soin))
    if 'TRAVAIL' in classes:
        return 'TRAVAIL'
    if 'APTITUDE' in classes:
        return 'APTITUDE'
    return None


def _est_proprietaire(request, consultation, medecin):
    """Le médecin connecté suit-il CETTE consultation ?"""
    if request.user.is_superuser:
        return True
    reference = consultation.medecin_du_jour
    return (medecin is not None and reference is not None
            and reference.id == medecin.id)


def _peut_lire(request, consultation, medecin):
    return (_est_proprietaire(request, consultation, medecin)
            or est_medecin_superviseur(request.user))


def _peut_ecrire(request, consultation, medecin):
    """Écrire, c'est suivre le dossier — le superviseur reste en lecture seule."""
    return _est_proprietaire(request, consultation, medecin)


def _consultation_demandee(request, source):
    """La consultation désignée par `consultation_id`, cloisonnée société."""
    identifiant = source.get('consultation_id')
    consultation = (Consultation.objects
                    .filter(id=identifiant)
                    .select_related('patient', 'patient__categorie_malade',
                                    'patient__categorie_malade__contrat',
                                    'patient__categorie_malade__division',
                                    'medecin', 'service_soin')
                    .prefetch_related('passages__motif',
                                      'passages__service_soin',
                                      'passages__medecin',
                                      'passages__infirmiere')
                    .first())
    if consultation is None:
        return None, "Consultation introuvable."
    refus = _refus_si_hors_societe(request.user, consultation, 'Cette consultation')
    if refus:
        return None, refus
    return consultation, None


# ---------------------------------------------------------------------------
# Lectures préparatoires
# ---------------------------------------------------------------------------

def _nombre(valeur):
    """Un nombre saisi en texte (« 37,5 », « 1.72 »), ou None."""
    try:
        return float(str(valeur).replace(',', '.').strip())
    except (TypeError, ValueError):
        return None


def _constantes_et_source(consultation, passage):
    """Les constantes à afficher, et d'où elles viennent.

    RÈGLE DEMANDÉE PAR LA TÂCHE : ne jamais présenter une mesure ancienne comme
    celle du triage actuel. On renvoie donc la VENUE porteuse et sa date ; à
    défaut de constantes de passage, la dernière mesure infirmière de la
    consultation, elle aussi datée.
    """
    ordre = []
    if passage is not None:
        ordre.append(passage)
    autres = [p for p in consultation.passages.all()
              if passage is None or p.id != passage.id]
    # La plus RÉCENTE d'abord : si la venue du jour n'a pas de constantes, on
    # veut la mesure la plus proche, jamais la première de l'épisode.
    ordre.extend(sorted(autres,
                        key=lambda p: (p.date_arrivee, p.id),
                        reverse=True))
    for venue in ordre:
        if venue.a_des_constantes():
            return constantes_du_passage(venue), venue
    mesure = (MesureSignesVitaux.objects
              .filter(passage=passage).order_by('-date', '-id').first()
              if passage is not None else None)
    if mesure is None:
        mesure = (MesureSignesVitaux.objects
                  .filter(consultation=consultation)
                  .order_by('-date', '-id').first())
    if mesure is not None:
        return {
            'temperature': mesure.temperature or '',
            'tention': mesure.tention or '',
            'pouls': mesure.pouls or '',
            'frequence_respiratoire': mesure.frequence_respiratoire or '',
            'saturation': mesure.saturation or '',
            'poids': '', 'taille': '', 'etat_general': '',
            'niveau_douleur': '', 'niveau_urgence': '',
        }, mesure
    return {}, None


def _imc(constantes):
    """IMC calculé à l'affichage, jamais enregistré."""
    poids = _nombre(constantes.get('poids'))
    taille = _nombre(constantes.get('taille'))
    if not poids or not taille or poids <= 0 or taille <= 0:
        return ''
    metres = taille / 100 if taille > 3 else taille
    if metres <= 0:
        return ''
    return round(poids / (metres * metres), 1)


def _champs_antecedents(source):
    """TOUS les champs d'antécédents accessibles — pas seulement le premier.

    `source` : la requête (elle porte `.user`) ou directement l'utilisateur.
    Cette double lecture permet au rapport d'impression de réutiliser la même
    règle sans fabriquer une fausse requête.

    CAUSE DU DÉFAUT CORRIGÉ (tâche 120, §1) : deux étapes « Antécédents »
    coexistent dans la base (une par succursale d'une même société), et leurs
    champs n'ont pas le même nombre d'options. L'ancienne version prenait
    `order_by('id').first()` : elle ne lisait que le premier champ (7 options)
    et ignorait le second (19 options). L'interface affichait donc six ou sept
    antécédents alors que le catalogue en contenait davantage.

    On renvoie désormais la LISTE des champs actifs. Le périmètre se lit sur
    l'ÉTAPE (`etape__sirccussal`), ce qui couvre aussi les champs antérieurs
    dont `sirccussal` serait NULL.
    """
    user = getattr(source, 'user', source)
    return list(EtapeChamp.objects
                .filter(code='antecedents', actif=True,
                        etape__actif=True,
                        etape__sirccussal__in=succursales_accessibles(user))
                .order_by('id'))


def _options_antecedents(champs):
    """Union des options actives de tous les champs, DÉDOUBLONNÉE par libellé.

    Les mêmes antécédents peuvent exister dans deux champs (deux succursales
    d'une même société). Les afficher deux fois serait une duplication ; on
    garde la première occurrence, et les autres identifiants restent valides
    en base (aucune donnée supprimée).
    """
    vus, options = set(), []
    for champ in champs:
        for option in champ.options.filter(actif=True).order_by('ordre', 'id'):
            cle = (option.libelle or '').strip().lower()
            if not cle or cle in vus:
                continue
            vus.add(cle)
            options.append(option)
    return options


def _antecedents_historiques(consultation, champs):
    """Les antécédents du DOSSIER, lus dans les consultations précédentes.

    `champs` est la liste des champs accessibles : l'exécution retenue peut
    appartenir à n'importe laquelle des étapes « Antécédents ». Les options
    sont dédoublonnées par libellé pour le même motif que la liste courante.

    Rend `(options, connu)` : `connu=False` signifie qu'aucune exécution
    antérieure n'existe — à distinguer d'une liste vide, qui veut dire
    « aucun antécédent coché ». La tâche interdit de confondre les deux.
    """
    if not champs or consultation.patient_id is None:
        return [], False
    execution = (ConsultationEtape.objects
                 .filter(etape_id__in=[c.etape_id for c in champs],
                         consultation__patient_id=consultation.patient_id)
                 .exclude(consultation_id=consultation.id)
                 .exclude(statut='EN_ATTENTE')
                 .order_by('-date_fin', '-id').first())
    if execution is None:
        return [], False
    valeurs = (ConsultationEtapeValeur.objects
               .filter(consultation_etape=execution,
                       champ_id__in=[c.id for c in champs],
                       option__isnull=False)
               .select_related('option')
               .order_by('option__ordre', 'option__id'))
    vus, options = set(), []
    for v in valeurs:
        cle = (v.option.libelle or '').strip().lower()
        if cle and cle not in vus:
            vus.add(cle)
            options.append(v.option)
    return options, True


# ----------------------------------------------------------------------
# TÂCHE 1426 — DOSSIER D'ANTÉCÉDENTS DU PATIENT DANS LA FICHE D'APTITUDE
# ----------------------------------------------------------------------
#
# LA SOURCE UNIQUE EST LE PATIENT, pas l'exécution d'une étape. L'ancien
# historique de la fiche ne lisait que la DERNIÈRE exécution « Antécédents »
# antérieure : un antécédent ajouté depuis le panneau de consultation, ou saisi
# dans un autre service, n'y apparaissait pas. `AntecedentPatient` est
# précisément le dossier longitudinal que la tâche 1426 a centralisé ; la fiche
# le lit donc, avec ses dates, ses précisions et son origine.

def _antecedents_patient_fiche(consultation):
    """Historique complet du patient, prêt à afficher dans la fiche d'aptitude.

    Mêmes lignes que le panneau de consultation — dates, catégories,
    descriptions, origine — et non de simples badges de libellés. La fiche est
    un écran de MÉDECINE DU TRAVAIL : elle doit voir les antécédents saisis en
    consultation classique, et réciproquement.
    """
    if consultation.patient_id is None:
        return []
    lignes = _antecedents_du_patient(consultation, inclure_supprimes=False)
    return [_serialiser_antecedent_patient(ligne, False, False)
            for ligne in lignes]


def _descriptions_antecedents_consultation(consultation):
    """{option_id: description} des antécédents de CETTE consultation.

    Sert à préremplir les champs de précision de la fiche quand on la rouvre :
    une correction ne doit pas effacer ce qui a déjà été écrit.
    """
    if consultation.patient_id is None:
        return {}
    return {entree.option_id: (entree.description or '')
            for entree in AntecedentPatient.objects
            .filter(consultation=consultation, supprime=False,
                    option__isnull=False)}


def _details_antecedents(data):
    """Précisions reçues de la fiche : {option_id: texte}.

    Accepte un dictionnaire (ce que l'écran envoie) ou une liste d'objets, pour
    ne pas casser un client resté ouvert pendant le déploiement. Les clés
    forgées ou non numériques sont ignorées.
    """
    brut = data.get('antecedents_details')
    details = {}
    if isinstance(brut, dict):
        iterable = brut.items()
    elif isinstance(brut, list):
        iterable = [(item.get('option_id'), item.get('description'))
                    for item in brut if isinstance(item, dict)]
    else:
        iterable = []
    for cle, valeur in iterable:
        try:
            option_id = int(cle)
        except (TypeError, ValueError):
            continue
        details[option_id] = (valeur or '').strip()
    return details


def _synchroniser_antecedents_fiche(fiche, consultation, options, details,
                                    user):
    """Reporte la sélection de la fiche dans le dossier du patient.

    MÊME RÈGLE QUE L'ÉTAPE « ANTÉCÉDENTS » : on crée une ligne quand elle
    manque, on met à jour la précision quand elle est fournie, et on NE
    SUPPRIME JAMAIS une ligne parce qu'une case a été décochée. Décocher dit
    « non confirmé à cette visite », pas « ce patient n'a jamais eu cela ».

    Une case simplement héritée, sans précision, ne fabrique pas de doublon
    quand le patient porte déjà ce libellé : la fiche est remplie à chaque
    visite, et empiler la même ligne à chaque fois rendrait l'historique
    illisible.
    """
    if consultation.patient_id is None:
        return
    for option in options:
        description = details.get(option.id) or None
        existantes = list(AntecedentPatient.objects
                          .filter(consultation=consultation, option=option,
                                  supprime=False)
                          .order_by('id'))
        if existantes:
            entree = existantes[0]
            if description and entree.description != description:
                entree.description = description
                entree.save(update_fields=['description', 'updated_at'])
            continue
        if not description and AntecedentPatient.objects.filter(
                patient=consultation.patient, supprime=False,
                libelle__iexact=option.libelle).exists():
            continue
        AntecedentPatient.objects.create(
            patient=consultation.patient,
            option=option,
            champ=option.champ,
            libelle=option.libelle,
            categorie=option.champ.libelle if option.champ else '',
            # Pas de champ date dans les formulaires : l'occurrence est datée
            # du jour où elle est enregistrée.
            date_antecedent=timezone.localdate(),
            description=description,
            consultation=consultation,
            passage=fiche.passage or consultation.dernier_passage,
            sirccussal=(consultation.patient.sirccussal
                        or consultation.sirccussal),
            user=user,
        )


def _motif_exige_precision(motif):
    """Le motif « Autre » de la médecine du travail exige une précision."""
    if motif is None:
        return False
    if motif.code == CODE_MOTIF_AUTRE:
        return True
    from .classification_services import ids_services_parcours
    if (motif.designation or '').strip().lower() != 'autre':
        return False
    ids = set(ids_services_parcours())
    return any(sid in ids for sid in motif.services.values_list('id', flat=True))


def _defauts_professionnels(consultation):
    """Préremplissage sans restructurer `Patient`.

    `Contrat` et `Division` existent déjà, mais le formulaire patient ne les
    saisit pas ; on les lit donc quand ils sont renseignés, et on retombe sur
    `Patient.profession` pour le poste.
    """
    patient = consultation.patient
    categorie = patient.categorie_malade if patient else None
    contrat = categorie.contrat if categorie else None
    division = categorie.division if categorie else None
    return {
        'employeur': ((contrat.designation or contrat.code)
                      if contrat else ''),
        'departement': (division.designation if division else ''),
        'poste': ((patient.profession or '') if patient else ''),
    }


def _texte(valeur, max_len=None):
    """Texte nettoyé, ou None. Une longueur explicite évite le débordement SQL."""
    texte = ('' if valeur is None else str(valeur)).strip()
    if max_len:
        texte = texte[:max_len]
    return texte or None


def _booleen_tristate(valeur):
    """`None` = non renseigné ; `True` = normal ; `False` = anormal."""
    if valeur in (None, '', 'null'):
        return None
    if isinstance(valeur, bool):
        return valeur
    texte = str(valeur).strip().lower()
    if texte in ('normal', 'true', '1', 'oui'):
        return True
    if texte in ('anormal', 'false', '0', 'non'):
        return False
    return None


def _identifiants(valeurs):
    if not isinstance(valeurs, (list, tuple)):
        return []
    return [int(v) for v in valeurs if str(v or '').strip().isdigit()]


# ---------------------------------------------------------------------------
# Hub « Médecine du travail » : consultations et fiches
# ---------------------------------------------------------------------------

def _consultations_aptitude_medecin(medecin, ouvertes=None):
    """Les consultations d'aptitude dont `medecin` est le référent.

    Le service peut être porté par l'épisode OU par une venue : la même règle
    que `Consult` (tâche 117), écrite une seule fois ici pour le hub.
    `ouvertes=True` restreint à la file de travail ; `None` couvre aussi les
    consultations terminées, nécessaires à la liste des fiches enregistrées.
    """
    if medecin is None:
        return Consultation.objects.none()
    # TÂCHE 137 — MÊME PÉRIMÈTRE QUE LES STATISTIQUES : le médecin ET la
    # structure accessible. La liste de travail et la synthèse ne peuvent donc
    # plus diverger sur les consultations retenues.
    qs = Consultation.objects.filter(
        sirccussal__in=succursales_accessibles(medecin.user))
    qs = filtrer_par_medecin_reference(qs, medecin.id)
    from .classification_services import ids_services_parcours
    ids_mt = ids_services_parcours()
    qs = qs.filter(Q(service_soin_id__in=ids_mt)
                   | Q(passages__service_soin_id__in=ids_mt))
    qs = qs.distinct()
    if ouvertes is True:
        qs = qs.exclude(statut='TERMINEE')
    elif ouvertes is False:
        qs = qs.filter(statut='TERMINEE')
    return (qs.select_related('patient', 'medecin', 'service_soin')
              .prefetch_related('passages__service_soin'))


@never_cache
@login_required
def medecine_travail(request):
    """Hub du module : onglets « Consultations » et « Fiches de consultation ».

    LA LISTE DES FICHES NE CRÉE RIEN. Elle lit les `FicheAptitudePhysique`
    déjà enregistrées, rattachées aux consultations d'aptitude du médecin
    connecté ; aucune consultation n'est dupliquée et aucune fiche n'est
    ouverte à l'affichage.
    """
    refus = _refus_si_pas_medecin(request)
    if refus:
        messages.error(request, refus)
        return redirect('centremedical:consultation')

    medecin = _medecin_connecte(request)
    if medecin is None:
        messages.error(request, "Aucune fiche praticien n'est rattachée à votre compte.")
        return redirect('gestionstock:home')

    # TÂCHE 133 — TROISIÈME SOUS-ONGLET : « Statistiques & Synthèse ».
    # Il vit DANS ce hub (pas de page d'accueil indépendante), et ses données
    # sont calculées côté serveur par `medecine_travail_stats`.
    onglet = (request.GET.get('onglet') or 'consultations').strip()
    if onglet not in ('consultations', 'fiches', 'statistiques'):
        onglet = 'consultations'
    # NAVIGATION INTERNE DU DOMAINE : aptitude physique ou consultation
    # médecine du travail. Le domaine reste le même ; seuls les parcours
    # affichés changent.
    parcours_filtre = _parcours_filtre(request)
    base_consultations = _consultations_aptitude_medecin(medecin)
    if parcours_filtre:
        from .classification_services import ids_services_parcours
        ids_parcours = ids_services_parcours(parcours_filtre)
        base_consultations = base_consultations.filter(
            Q(service_soin_id__in=ids_parcours)
            | Q(passages__service_soin_id__in=ids_parcours)).distinct()
    consultations = (base_consultations.exclude(statut='TERMINEE')
                     .order_by('-created_at'))
    fiches = (FicheAptitudePhysique.objects
              .filter(consultation__in=base_consultations)
              .select_related('consultation', 'consultation__patient',
                              'consultation__medecin', 'valide_par',
                              'consultation__service_soin')
              # `medecin_du_jour` lit les passages : une requête par ligne
              # sans ce prefetch, sur une liste qui peut être longue.
              .prefetch_related('consultation__passages__medecin')
              .order_by('-created_at'))

    contexte = {
        'onglet': onglet,
        'consultations': consultations,
        'fiches': fiches,
        'medecin': medecin,
        'parcours_filtre': parcours_filtre,
    }
    if onglet == 'statistiques':
        # UNE SEULE CHARGE : les options de filtres et le premier jeu de
        # chiffres arrivent avec la page. Les actualisations suivantes passent
        # par `medecine_travail_statistiques`, qui ne renvoie QUE du JSON.
        from .medecine_travail_stats import options_filtres, statistiques
        contexte['options_statistiques'] = options_filtres(
            request.user, parcours_filtre)
        contexte['stats_initiales'] = statistiques(request)
    return render(request, 'medecine_travail.html', contexte)


def _refus_si_pas_praticien(request):
    """Refus d'un compte sans fiche `Medecin`, sauf administrateur global.

    Le poste MEDECIN ne suffit pas : un compte qui n'a pas de fiche praticien
    n'a AUCUNE consultation affectée. Le périmètre étendu reste réservé à
    l'administrateur global non-superviseur (tâche 137).
    """
    from .medecine_travail_stats import perimetre_etendu
    if _medecin_connecte(request) is None and not perimetre_etendu(request.user):
        return "Aucune fiche praticien n'est rattachée à votre compte."
    return None


@never_cache
@login_required
def medecine_travail_statistiques(request):
    """GET — toutes les statistiques d'aptitude, filtrées, en une réponse."""
    refus = _refus_si_pas_medecin(request) or _refus_si_pas_praticien(request)
    if refus:
        return JsonResponse({'error': refus}, status=403, safe=False)
    from .medecine_travail_stats import statistiques
    return JsonResponse(statistiques(request), safe=False)


@never_cache
@login_required
def medecine_travail_statistiques_liste(request):
    """GET ?type=travailleurs|consultations|visites — liste détaillée paginée."""
    refus = _refus_si_pas_medecin(request) or _refus_si_pas_praticien(request)
    if refus:
        return JsonResponse({'error': refus}, status=403, safe=False)
    from .medecine_travail_stats import liste_detaillee
    return JsonResponse(liste_detaillee(request), safe=False)


@never_cache
@login_required
def aptitude_rapport_identites(request):
    """GET — PDF des identités des patients du périmètre filtré."""
    refus = _refus_si_pas_medecin(request) or _refus_si_pas_praticien(request)
    if refus:
        return HttpResponse(refus, status=403)
    from .aptitude_exports import generer_rapport_identites_pdf
    try:
        pdf = generer_rapport_identites_pdf(request)
    except Exception as exc:
        return HttpResponse("La génération du rapport a échoué : %s" % exc,
                            status=500)
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = (
        'inline; filename="rapport_identites_aptitude.pdf"')
    return response


@never_cache
@login_required
def aptitude_rapport_recommandations(request):
    """GET — PDF des recommandations, une ligne par fiche du périmètre."""
    refus = _refus_si_pas_medecin(request) or _refus_si_pas_praticien(request)
    if refus:
        return HttpResponse(refus, status=403)
    from .aptitude_exports import generer_rapport_recommandations_pdf
    try:
        pdf = generer_rapport_recommandations_pdf(request)
    except Exception as exc:
        return HttpResponse("La génération du rapport a échoué : %s" % exc,
                            status=500)
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = (
        'inline; filename="rapport_recommandations_aptitude.pdf"')
    return response


@never_cache
@login_required
def medecine_travail_synthese_imprimer(request):
    """GET — PDF de la synthèse, calculé avec les MÊMES filtres que l'écran."""
    refus = _refus_si_pas_medecin(request) or _refus_si_pas_praticien(request)
    if refus:
        return HttpResponse(refus, status=403)
    from .medecine_travail_stats import statistiques
    from .medecine_travail_synthese_report import generer_synthese_pdf
    try:
        pdf = generer_synthese_pdf(request, statistiques(request))
    except Exception as exc:  # message visible, jamais une page blanche
        return HttpResponse("La génération de la synthèse a échoué : %s" % exc,
                            status=500)
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = (
        'inline; filename="synthese_medecine_travail.pdf"')
    return response


@never_cache
@login_required
def medecine_travail_liste_datatable(request):
    """GET — liste détaillée au format DataTables (server-side).

    Mêmes permissions et même requête que la synthèse : la liste ne peut pas
    montrer une consultation qu'un autre écran cache.
    """
    refus = _refus_si_pas_medecin(request) or _refus_si_pas_praticien(request)
    if refus:
        return JsonResponse({'error': refus}, status=403, safe=False)
    from .medecine_travail_stats import liste_datatable
    return JsonResponse(liste_datatable(request), safe=False)


@never_cache
@login_required
def medecine_travail_liste_imprimer(request):
    """GET — PDF d'une liste, sur TOUS les résultats filtrés."""
    refus = _refus_si_pas_medecin(request) or _refus_si_pas_praticien(request)
    if refus:
        return HttpResponse(refus, status=403)
    from .medecine_travail_liste_report import generer_liste_pdf
    from .medecine_travail_stats import (contexte_liste,
                                         lignes_liste_complete,
                                         normaliser_type_liste)
    type_liste = normaliser_type_liste(request.GET.get('type'))
    try:
        pdf = generer_liste_pdf(
            request, type_liste,
            lignes_liste_complete(request, type_liste),
            contexte_liste(request))
    except Exception as exc:  # message visible, jamais une page blanche
        return HttpResponse("La génération de la liste a échoué : %s" % exc,
                            status=500)
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = (
        'inline; filename="liste_%s.pdf"' % type_liste)
    return response


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------

def _consultation_issue_rdv(consultation):
    """La consultation provient-elle d'un rendez-vous honoré ?"""
    if consultation is None:
        return False
    return consultation.passages.filter(
        rendez_vous__isnull=False, rendez_vous__statut='HONORE').exists()


@never_cache
@login_required
def aptitude_physique(request):
    """La fiche d'aptitude physique d'une consultation."""
    refus = _refus_si_pas_medecin(request)
    if refus:
        messages.error(request, refus)
        return redirect('centremedical:consultation')

    consultation, erreur = _consultation_demandee(request, request.GET)
    if erreur:
        messages.error(request, erreur)
        return redirect('centremedical:consultation')

    passage = _passage_aptitude(consultation)
    parcours = _parcours_fiche(consultation, passage)
    if parcours is None:
        messages.error(request, "Cette consultation ne relève pas de la médecine "
                                "du travail : aucun service d'aptitude physique ou "
                                "de consultation médecine du travail n'y est rattaché.")
        return redirect('%s?consultation_id=%s'
                        % (reverse('centremedical:consultation'), consultation.id))

    medecin = _medecin_connecte(request)
    if not _peut_lire(request, consultation, medecin):
        messages.error(request, "Cette consultation ne vous est pas accessible.")
        return redirect('centremedical:consultation')

    fiche = FicheAptitudePhysique.objects.filter(consultation=consultation).first()
    defauts = _defauts_professionnels(consultation)
    constantes, source_constantes = _constantes_et_source(consultation, passage)
    champs = _champs_antecedents(request)
    options_antecedents = _options_antecedents(champs)
    # TÂCHE 1426 — précisions déjà enregistrées POUR CETTE CONSULTATION, pour
    # préremplir les champs de description à la réouverture de la fiche.
    descriptions_fiche = _descriptions_antecedents_consultation(consultation)
    for option in options_antecedents:
        option.description_fiche = descriptions_fiche.get(option.id, '')
    historique, historique_connu = _antecedents_historiques(consultation, champs)
    # Sélection courante, comparée par LIBELLÉ : deux champs peuvent porter la
    # même option sous deux identifiants ; l'écran doit reconnaître la valeur
    # quelle que soit la ligne d'origine.
    antecedents_libelles = ({(o.libelle or '').strip().lower()
                             for o in fiche.antecedents.all()}
                            if fiche is not None else set())

    # NUMÉRO D'IDENTIFICATION DU PATIENT (tâche 119) : le numéro de fiche
    # GÉNÉRÉ À LA CRÉATION (`Patient.email`, ex. 037/26/QKT), et non la clé
    # technique `Patient.id`. Si le champ porte une vraie adresse e-mail, on ne
    # l'affiche pas comme un identifiant ; aucune valeur n'est inventée.
    numero_identification = ''
    if consultation.patient is not None:
        candidat = (consultation.patient.email or '').strip()
        if candidat and '@' not in candidat:
            numero_identification = candidat

    motif = passage.motif if passage else None
    peut_ecrire = _peut_ecrire(request, consultation, medecin)
    consultation_close = consultation.statut == 'TERMINEE'
    fiche_validee = bool(fiche and fiche.date_validation)
    # La PAGE est en lecture seule pour un non-propriétaire ou un épisode clos.
    #
    # TÂCHE 132 — UNE FICHE VALIDÉE RESTE MODIFIABLE. Seule une consultation
    # CLÔTURÉE verrouille les champs ; la validation de la fiche ne les verrouille
    # plus. La validation n'est jamais retirée à l'ouverture du formulaire : elle
    # est conservée, et chaque correction est journalisée.
    lecture_seule = consultation_close or not peut_ecrire
    champs_verrouilles = lecture_seule

    # CERTIFICATS (tâche 121) : seules les DÉLIVRANCES déjà enregistrées sont
    # listées ; on n'en crée aucune à l'affichage de la page.
    certificats = (CertificatAptitude.objects
                   .filter(consultation=consultation)
                   .select_related('medecin_signataire')
                   .order_by('-date_delivrance'))
    peut_certificat = bool(fiche and fiche.date_validation and fiche.aptitude)

    # TÂCHE 132 — JOURNAL DES CORRECTIONS, ET CERTIFICAT À RENOUVELER.
    #
    # Une fiche validée peut être corrigée ; chaque correction est journalisée.
    # Un certificat déjà délivré garde son instantané : si la fiche a été
    # corrigée APRÈS la dernière délivrance, l'écran le signale, et la délivrance
    # existante crée une NOUVELLE référence (aucun instantané n'est réécrit).
    modifications = []
    if fiche is not None:
        for modification in (fiche.modifications
                             .select_related('utilisateur')
                             .order_by('-created_at', '-id')[:50]):
            try:
                details = json.loads(modification.champs or '{}')
            except (TypeError, ValueError):
                details = {}
            modifications.append({
                'modification': modification,
                'details': [
                    {'champ': LIBELLES_CHAMPS.get(nom, nom),
                     'avant': _valeur_affichable(nom, valeurs.get('avant')),
                     'apres': _valeur_affichable(nom, valeurs.get('apres'))}
                    for nom, valeurs in details.items()
                    if isinstance(valeurs, dict)
                ],
            })
    dernier_certificat = certificats.first() if certificats else None
    derniere_correction = (modifications[0]['modification'].created_at
                           if modifications else None)
    certificat_a_renouveler = bool(
        dernier_certificat and derniere_correction
        and derniere_correction > dernier_certificat.date_delivrance)

    if source_constantes is None:
        source_libelle, source_date = '', ''
    elif isinstance(source_constantes, MesureSignesVitaux):
        source_libelle = 'Mesure infirmière'
        source_date = source_constantes.date.strftime('%d/%m/%Y')
        if source_constantes.heure:
            source_date += ' ' + source_constantes.heure.strftime('%H:%M')
    else:
        source_libelle = 'Triage / venue'
        source_date = (source_constantes.date_arrivee.strftime('%d/%m/%Y')
                       if source_constantes.date_arrivee else '')
        if source_constantes.heure_arrivee:
            source_date += ' ' + source_constantes.heure_arrivee.strftime('%H:%M')

    gabarit = ('consultation_travail.html' if parcours == 'TRAVAIL'
               else 'aptitude_physique.html')
    retour_parcours = (request.GET.get('parcours') or '').strip().lower()
    if retour_parcours not in ('aptitude', 'travail'):
        retour_parcours = ''
    return render(request, gabarit, {
        'consultation': consultation,
        'rendez_vous_honore': _consultation_issue_rdv(consultation),
        'parcours': parcours,
        'retour_parcours': retour_parcours,
        'patient': consultation.patient,
        'numero_identification': numero_identification,
        'passage': passage,
        'fiche': fiche,
        'lecture_seule': lecture_seule,
        'champs_verrouilles': champs_verrouilles,
        'fiche_validee': fiche_validee,
        'certificats': certificats,
        'modifications': modifications,
        'certificat_a_renouveler': certificat_a_renouveler,
        'peut_delivrer_certificat': peut_ecrire and peut_certificat,
        'peut_previsualiser_certificat': (
            peut_ecrire or est_medecin_superviseur(request.user)) and peut_certificat,
        'peut_valider': (peut_ecrire and not consultation_close
                         and not fiche_validee),
        'peut_cloturer': (peut_ecrire and not consultation_close),
        'est_superviseur': (est_medecin_superviseur(request.user)
                            and not _est_proprietaire(request, consultation, medecin)),
        'medecin_responsable': consultation.medecin_du_jour,
        'date_validation': fiche.date_validation if fiche else None,
        'date_cloture': consultation.date_cloture,
        'age': _age_texte(consultation.patient.date_nais
                          if consultation.patient else None),
        'motif': motif,
        'motif_est_autre': _motif_exige_precision(motif),
        'motif_precision': (passage.motif_precision if passage else '') or '',
        'defauts': defauts,
        'risques_ids': (set(fiche.risques.values_list('id', flat=True))
                        if fiche else set()),
        'epi_ids': (set(fiche.epi.values_list('id', flat=True))
                    if fiche else set()),
        'antecedents_ids': (set(fiche.antecedents.values_list('id', flat=True))
                            if fiche else set()),
        'antecedents_libelles': antecedents_libelles,
        'source_libelle': source_libelle,
        'source_date': source_date,
        'risques_dispo': list(filtrer_par_societe(RisqueProfessionnel.objects, request.user)
                              .filter(actif=True).order_by('ordre', 'designation')),
        'epi_dispo': list(filtrer_par_societe(EPI.objects, request.user)
                          .filter(actif=True).order_by('ordre', 'designation')),
        'options_antecedents': options_antecedents,
        # TÂCHE 1426 — dossier longitudinal du patient : dates, précisions,
        # origine. L'ancien historique (badges de la dernière exécution) reste
        # fourni en repli pour les bases où la reprise n'aurait pas tourné.
        'antecedents_patient': _antecedents_patient_fiche(consultation),
        'historique_antecedents': historique,
        'historique_connu': historique_connu,
        'constantes': constantes,
        'source_constantes': source_constantes,
        'imc': _imc(constantes),
        # SECTION 5 — UNIQUEMENT LES EXAMENS DEMANDÉS DEPUIS CETTE FICHE
        # (tâche 120, §2.B). Les examens de la consultation générale ne sont
        # ni affichés ici ni modifiés : ils gardent `fiche_aptitude = NULL`.
        # `avec_rapport` (tâche 123, §1) : la fenêtre « Voir » affiche le
        # compte rendu global de la prescription, en plus du résultat.
        'examens': (_demandes_examen_consultation(
            consultation, fiche_aptitude=fiche, avec_rapport=True)
            if fiche is not None else []),
        'aptitudes': APTITUDES,
        'service_libelle': (
            'Médecine du travail — consultation' if parcours == 'TRAVAIL'
            else 'Médecine du travail — aptitude physique'
            if parcours == 'APTITUDE' else ''),
    })


@never_cache
@login_required
def aptitude_physique_imprimer(request):
    """GET — le PDF de la fiche d'aptitude (tâche 119).

    LECTURE SEULE, et mêmes permissions que la page : le médecin en charge ou
    un superviseur. Le rapport est construit à partir de LA consultation
    demandée, jamais d'une autre consultation du même patient.
    """
    refus = _refus_si_pas_medecin(request)
    if refus:
        return HttpResponse(refus, status=403)
    consultation, erreur = _consultation_demandee(request, request.GET)
    if erreur:
        return HttpResponse(erreur, status=404)
    medecin = _medecin_connecte(request)
    if not _peut_lire(request, consultation, medecin):
        return HttpResponse("Accès refusé à cette fiche.", status=403)

    fiche = FicheAptitudePhysique.objects.filter(consultation=consultation).first()
    if fiche is None:
        return HttpResponse(
            "Aucune fiche d'aptitude n'a été enregistrée pour cette consultation.",
            status=404)

    from .aptitude_report import generer_fiche_aptitude_pdf
    try:
        pdf = generer_fiche_aptitude_pdf(consultation, fiche, request.user)
    except Exception as exc:  # le message est visible, jamais une page blanche
        return HttpResponse("La génération du rapport a échoué : %s" % exc,
                            status=500)

    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = (
        'inline; filename="fiche_aptitude_%s.pdf"' % consultation.id)
    return response


# ---------------------------------------------------------------------------
# Enregistrement progressif
# ---------------------------------------------------------------------------

@login_required
def aptitude_physique_enregistrer(request):
    """POST JSON — enregistre UNE section, sans toucher aux autres.

    C'est ce qui rend la saisie PROGRESSIVE : chaque section envoie seulement
    ses champs, et les champs absents du corps ne sont pas modifiés. Aucune
    section ne bloque les suivantes.
    """
    if request.method != 'POST':
        return JsonResponse({'error': 'Méthode non autorisée'}, status=405, safe=False)

    try:
        data = json.loads(request.body or '{}')
    except (TypeError, ValueError):
        return JsonResponse({'error': 'Données illisibles.'}, status=400, safe=False)

    refus = _refus_si_pas_medecin(request)
    if refus:
        return JsonResponse({'error': refus}, status=403, safe=False)

    consultation, erreur = _consultation_demandee(request, data)
    if erreur:
        return JsonResponse({'error': erreur}, status=404, safe=False)

    medecin = _medecin_connecte(request)
    if not _peut_ecrire(request, consultation, medecin):
        return JsonResponse({'error': "Seul le médecin en charge de cette "
                                      "consultation peut la modifier."},
                            status=403, safe=False)
    refus = _refus_si_cloturee(consultation)
    if refus:
        return JsonResponse({'error': refus}, status=400, safe=False)

    passage = _passage_aptitude(consultation)
    parcours = _parcours_fiche(consultation, passage)
    if parcours is None:
        return JsonResponse({'error': "Cette consultation ne relève pas de la "
                                      "médecine du travail."},
                            status=400, safe=False)

    section = str(data.get('section') or '').strip()
    sections_valides = ('1', '2', '3', '4', '5', '6', '7') if parcours == 'TRAVAIL' else ('1', '2', '3', '4', '5', '6')
    if section not in sections_valides:
        return JsonResponse({'error': 'Section inconnue.'}, status=400, safe=False)

    # TÂCHE 132 — LA VALIDATION NE VERROUILLE PLUS LA FICHE.
    #
    # Une fiche validée, même avec un certificat déjà délivré, reste modifiable.
    # Seule la CLÔTURE de la consultation l'interdit : `_refus_si_cloturee` a
    # déjà répondu plus haut. La validation (`date_validation`, `valide_par`)
    # n'est jamais retirée ici : la correction est une écriture de plus, tracée
    # dans `ModificationFicheAptitude`.

    # TOUT EST VALIDÉ AVANT LA MOINDRE ÉCRITURE : un refus ne doit pas laisser
    # une fiche vide (ou à moitié remplie) en base.
    #
    # CHAMPS OBLIGATOIRES (tâche 120, §4) : un par section au moins, et le
    # premier champ principal quand il est pertinent. Les champs médicaux
    # réellement facultatifs (observations, vision, examens) ne sont pas
    # forcés ; « aucun antécédent » et « aucun examen » restent des réponses
    # valides, mais la section doit avoir été enregistrée.
    if section == '1':
        if not _texte(data.get('employeur'), 150):
            return JsonResponse({
                'error': "Section 1 — Identification : renseignez l'employeur."
            }, status=400, safe=False)
        precision = _texte(data.get('motif_precision'), 250)
        if _motif_exige_precision(passage.motif if passage else None) and not precision:
            return JsonResponse({
                'error': "Section 1 — Identification : précisez le motif « Autre »."
            }, status=400, safe=False)
    if section == '2':
        if not _texte(data.get('taches_principales')):
            return JsonResponse({
                'error': "Section 2 — Poste et risques : renseignez les tâches principales."
            }, status=400, safe=False)
    if section == '3' and parcours == 'TRAVAIL':
        if not _texte(data.get('anamnese_histoire')):
            return JsonResponse({
                'error': "Section 3 — Anamnèse : renseignez l'histoire de la maladie."
            }, status=400, safe=False)
    if section == '4' and parcours == 'TRAVAIL':
        if not _texte(data.get('evaluation_fonctionnelle')):
            return JsonResponse({
                'error': "Section 5 — Évaluation fonctionnelle : renseignez les "
                         "capacités et limitations."
            }, status=400, safe=False)
    if section == '4':
        if _booleen_tristate(data.get('etat_general_normal')) is None:
            return JsonResponse({
                'error': "Section 4 — Examen clinique : renseignez l'état général "
                         "(normal ou anormal)."
            }, status=400, safe=False)
    # SECTION 5 — EXAMENS COMPLÉMENTAIRES : FACULTATIVE. Aucun examen n'est
    # obligatoire, et la synthèse ne l'est pas non plus : le médecin peut
    # valider une fiche sans demander d'examen. `examens_renseignes` reste
    # renseigné à l'enregistrement, mais ne bloque rien.
    if section == '6':
        aptitude = _texte(data.get('aptitude'), 30)
        if parcours == 'TRAVAIL':
            if not _texte(data.get('decision_travail')):
                return JsonResponse({
                    'error': "Section 6 — Conclusion : renseignez la décision "
                             "de médecine du travail."
                }, status=400, safe=False)
        elif not aptitude:
            return JsonResponse({
                'error': "Section 6 — Synthèse : choisissez la conclusion d'aptitude."
            }, status=400, safe=False)
        if aptitude and aptitude not in APTITUDES_CODES:
            return JsonResponse({'error': "Conclusion d'aptitude invalide."},
                                status=400, safe=False)
        if (aptitude == 'APTE_RESTRICTIONS'
                and not _texte(data.get('restrictions'))):
            return JsonResponse({
                'error': "Section 6 — Synthèse : précisez les restrictions pour "
                         "une aptitude avec restrictions."
            }, status=400, safe=False)
        date_reevaluation = _texte(data.get('date_reevaluation'), 10)
        if date_reevaluation:
            try:
                datetime.strptime(date_reevaluation, '%Y-%m-%d')
            except ValueError:
                return JsonResponse({'error': "Date de réévaluation invalide."},
                                    status=400, safe=False)

    with transaction.atomic():
        fiche, _creee = FicheAptitudePhysique.objects.get_or_create(
            consultation=consultation,
            defaults={'passage': passage,
                      'parcours': parcours,
                      'sirccussal': consultation.sirccussal,
                      'user': request.user})
        if fiche.passage_id is None and passage is not None:
            fiche.passage = passage
        if fiche.parcours != parcours:
            fiche.parcours = parcours
            fiche.save(update_fields=['parcours', 'updated_at'])

        # ------------------------------------------------------------------
        # ÉTAT AVANT ÉCRITURE (tâche 132) — pour le journal des corrections.
        # Capturé AVANT la moindre modification, y compris les relations.
        # ------------------------------------------------------------------
        noms_suivis = CHAMPS_PAR_SECTION[section]
        avant = {nom: getattr(fiche, nom) for nom in noms_suivis}
        avant_validee = bool(fiche.date_validation)
        avant_m2m = {}
        if section == '2':
            avant_m2m['risques'] = sorted(
                (x or '') for x in fiche.risques.values_list('designation', flat=True))
            avant_m2m['epi'] = sorted(
                (x or '') for x in fiche.epi.values_list('designation', flat=True))
        elif section == '3':
            avant_m2m['antecedents'] = sorted(
                (x or '') for x in fiche.antecedents.values_list('libelle', flat=True))
        avant_motif = passage.motif_precision if passage is not None else None

        champs = []
        if section == '1':
            fiche.employeur = _texte(data.get('employeur'), 150)
            fiche.departement = _texte(data.get('departement'), 150)
            fiche.poste = _texte(data.get('poste'), 150)
            champs = ['employeur', 'departement', 'poste']

            precision = _texte(data.get('motif_precision'), 250)
            if passage is not None:
                passage.motif_precision = precision
                passage.save(update_fields=['motif_precision', 'updated_at'])

        elif section == '2':
            fiche.taches_principales = _texte(data.get('taches_principales'))
            fiche.autres_risques = _texte(data.get('autres_risques'))
            fiche.autres_epi = _texte(data.get('autres_epi'), 250)
            for nom in ('contraintes_physiques', 'contraintes_posturales',
                        'expositions_risques', 'contraintes_environnementales',
                        'difficultes_travail', 'poste_observations'):
                setattr(fiche, nom, _texte(data.get(nom)))
            champs = ['taches_principales', 'autres_risques', 'autres_epi',
                      'contraintes_physiques', 'contraintes_posturales',
                      'expositions_risques', 'contraintes_environnementales',
                      'difficultes_travail', 'poste_observations']
            if parcours == 'TRAVAIL':
                fiche.employeur = _texte(data.get('employeur'), 150)
                fiche.departement = _texte(data.get('departement'), 150)
                fiche.poste = _texte(data.get('poste'), 150)
                champs += ['employeur', 'departement', 'poste']
            # Les identifiants forgees sont IGNORES : on ne garde que les
            # référentiels ACTIFS de la société.
            risques = (filtrer_par_societe(RisqueProfessionnel.objects, request.user)
                       .filter(actif=True, id__in=_identifiants(data.get('risques'))))
            epis = (filtrer_par_societe(EPI.objects, request.user)
                    .filter(actif=True, id__in=_identifiants(data.get('epi'))))
            fiche.save(update_fields=champs + ['passage', 'updated_at'])
            fiche.risques.set(risques)
            fiche.epi.set(epis)

        elif section == '3':
            fiche.antecedents_precisions = _texte(data.get('antecedents_precisions'))
            fiche.traitements_en_cours = _texte(data.get('traitements_en_cours'))
            fiche.antecedents_professionnels = _texte(
                data.get('antecedents_professionnels'))
            # Même une sélection VIDE est une réponse : la section a été remplie.
            fiche.antecedents_renseignes = True
            fiche.anamnese_histoire = _texte(data.get('anamnese_histoire'))
            fiche.anamnese_evolution = _texte(data.get('anamnese_evolution'))
            fiche.anamnese_complementaire = _texte(data.get('anamnese_complementaire'))
            champs = ['antecedents_precisions', 'traitements_en_cours',
                      'antecedents_professionnels', 'antecedents_renseignes',
                      'anamnese_histoire', 'anamnese_evolution',
                      'anamnese_complementaire']
            # MÊME UNION QUE L'ÉCRAN : les identifiants reçus sont validés
            # contre les options de TOUS les champs accessibles, jamais contre
            # un seul. Un identifiant forgé ou d'une autre société est ignoré.
            fiche.save(update_fields=champs + ['passage', 'updated_at'])
            # Le nouveau parcours médecine du travail ne présente pas la grille
            # d'antécédents : absence du champ = ne rien changer. Le parcours
            # aptitude, lui, envoie toujours sa sélection (même vide).
            if 'antecedents' in data:
                options_disponibles = {o.id: o
                                       for o in _options_antecedents(
                                           _champs_antecedents(request))}
                options = [options_disponibles[i]
                           for i in _identifiants(data.get('antecedents'))
                           if i in options_disponibles]
                fiche.antecedents.set(options)
                # TÂCHE 1426 — LA FICHE ALIMENTE LE DOSSIER DU PATIENT. On ne se
                # contente pas de la sélection M2M de la fiche : chaque antécédent
                # confirmé entre dans l'historique longitudinal, avec sa précision
                # et la date du jour. C'est ce qui rend le suivi possible d'un
                # service à l'autre.
                _synchroniser_antecedents_fiche(
                    fiche, consultation, options,
                    _details_antecedents(data), request.user)

        elif section == '4':
            for nom in ('etat_general_normal', 'cardiovasculaire_normal',
                        'respiratoire_normal', 'locomoteur_normal',
                        'neurologique_normal', 'orl_audition_normal'):
                setattr(fiche, nom, _booleen_tristate(data.get(nom)))
                champs.append(nom)
            fiche.vision_od = _texte(data.get('vision_od'), 50)
            fiche.vision_og = _texte(data.get('vision_og'), 50)
            fiche.observations_cliniques = _texte(data.get('observations_cliniques'))
            fiche.evaluation_fonctionnelle = _texte(
                data.get('evaluation_fonctionnelle'))
            champs += ['vision_od', 'vision_og', 'observations_cliniques',
                       'evaluation_fonctionnelle']

        elif section == '5':
            fiche.resultats_interpretation = _texte(
                data.get('resultats_interpretation'))
            # La section a été examinée, même sans examen demandé.
            fiche.examens_renseignes = True
            champs = ['resultats_interpretation', 'examens_renseignes']

        elif section == '6':
            fiche.elements_medicaux = _texte(data.get('elements_medicaux'))
            fiche.compatibilite_poste = _texte(data.get('compatibilite_poste'))
            fiche.conclusion_medicale = _texte(data.get('conclusion_medicale'))
            fiche.aptitude = _texte(data.get('aptitude'), 30)
            fiche.restrictions = _texte(data.get('restrictions'))
            fiche.recommandations = _texte(data.get('recommandations'))
            date_reevaluation = _texte(data.get('date_reevaluation'), 10)
            fiche.date_reevaluation = (
                datetime.strptime(date_reevaluation, '%Y-%m-%d').date()
                if date_reevaluation else None)
            fiche.decision_travail = _texte(data.get('decision_travail'))
            fiche.recommandations_professionnelles = _texte(
                data.get('recommandations_professionnelles'))
            for nom in ('date_debut_repos', 'date_fin_repos', 'date_reprise'):
                brut = _texte(data.get(nom), 10)
                setattr(fiche, nom,
                        datetime.strptime(brut, '%Y-%m-%d').date()
                        if brut else None)
            champs = ['elements_medicaux', 'compatibilite_poste',
                      'conclusion_medicale', 'aptitude', 'restrictions',
                      'recommandations', 'date_reevaluation', 'decision_travail',
                      'date_debut_repos', 'date_fin_repos', 'date_reprise',
                      'recommandations_professionnelles']

        elif section == '7':
            fiche.documents_produits = _texte(data.get('documents_produits'))
            fiche.consignes_suivi = _texte(data.get('consignes_suivi'))
            fiche.orientation_suivi = _texte(data.get('orientation_suivi'), 150)
            fiche.suivi_observations = _texte(data.get('suivi_observations'))
            brut = _texte(data.get('date_prochain_controle'), 10)
            fiche.date_prochain_controle = (
                datetime.strptime(brut, '%Y-%m-%d').date() if brut else None)
            champs = ['documents_produits', 'consignes_suivi',
                      'date_prochain_controle', 'orientation_suivi',
                      'suivi_observations']

        if champs:
            fiche.save(update_fields=champs + (['passage'] if fiche.passage_id else [])
                                         + ['updated_at'])

        # ------------------------------------------------------------------
        # JOURNALISATION (tâche 132) — APRÈS toutes les écritures de la section,
        # relations comprises. On n'écrit une ligne que si quelque chose a
        # réellement changé : un enregistrement sans modification n'encombre
        # pas le journal.
        # ------------------------------------------------------------------
        details = {}
        for nom in noms_suivis:
            ancienne, nouvelle = avant.get(nom), getattr(fiche, nom)
            if ancienne != nouvelle:
                details[nom] = {'avant': ancienne, 'apres': nouvelle}
        if section == '2':
            apres_risques = sorted(
                (x or '') for x in fiche.risques.values_list('designation', flat=True))
            if avant_m2m.get('risques') != apres_risques:
                details['risques'] = {'avant': avant_m2m.get('risques'),
                                      'apres': apres_risques}
            apres_epi = sorted(
                (x or '') for x in fiche.epi.values_list('designation', flat=True))
            if avant_m2m.get('epi') != apres_epi:
                details['epi'] = {'avant': avant_m2m.get('epi'),
                                  'apres': apres_epi}
        elif section == '3':
            apres_antecedents = sorted(
                (x or '') for x in fiche.antecedents.values_list('libelle', flat=True))
            if avant_m2m.get('antecedents') != apres_antecedents:
                details['antecedents'] = {'avant': avant_m2m.get('antecedents'),
                                          'apres': apres_antecedents}
        if section == '1' and passage is not None:
            if avant_motif != passage.motif_precision:
                details['motif_precision'] = {'avant': avant_motif,
                                              'apres': passage.motif_precision}
        if details:
            ModificationFicheAptitude.objects.create(
                fiche=fiche,
                consultation=consultation,
                utilisateur=request.user,
                section=section,
                fiche_validee=avant_validee,
                champs=json.dumps(details, ensure_ascii=False, default=str),
            )

    return JsonResponse({'ok': True, 'message': 'Section enregistrée.',
                         'section': section}, safe=False)


# ---------------------------------------------------------------------------
# Validation médicale
# ---------------------------------------------------------------------------

@login_required
def aptitude_physique_valider(request):
    """POST — VALIDE LA FICHE (tâche 120, §3).

    CETTE ACTION EST DISTINCTE DE LA CLÔTURE. Elle atteste la conclusion
    d'aptitude et renseigne `valide_par`/`date_validation` ; elle ne touche
    pas au statut de la consultation, qui reste clôturable par l'action
    « Clôturer la consultation » (mécanisme existant). Les deux opérations
    ont donc deux messages distincts, et leurs transitions de statut sont
    respectées.

    La fiche est refusée AVANT l'écriture si une section obligatoire n'a pas
    été renseignée. Le message nomme la section et le champ à corriger.
    """
    if request.method != 'POST':
        return JsonResponse({'error': 'Méthode non autorisée'}, status=405, safe=False)

    refus = _refus_si_pas_medecin(request)
    if refus:
        return JsonResponse({'error': refus}, status=403, safe=False)

    consultation, erreur = _consultation_demandee(request, request.POST)
    if erreur:
        return JsonResponse({'error': erreur}, status=404, safe=False)

    medecin = _medecin_connecte(request)
    if not _peut_ecrire(request, consultation, medecin):
        return JsonResponse({'error': "Seul le médecin en charge de cette "
                                      "consultation peut la valider."},
                            status=403, safe=False)
    if consultation.statut == 'TERMINEE':
        return JsonResponse({'error': "Cette consultation est déjà clôturée."},
                            status=400, safe=False)

    fiche = FicheAptitudePhysique.objects.filter(consultation=consultation).first()
    if fiche is None:
        return JsonResponse({
            'error': "Aucune fiche n'a encore été enregistrée pour cette consultation."
        }, status=400, safe=False)
    if fiche.date_validation is not None:
        return JsonResponse({'error': "Cette fiche est déjà validée."},
                            status=400, safe=False)

    # ------------------------------------------------------------------
    # CHAMPS OBLIGATOIRES, SECTION PAR SECTION (tâche 120, §4)
    # ------------------------------------------------------------------
    manquants = []
    if not (fiche.employeur or '').strip():
        manquants.append("Section 1 — Identification : employeur")
    if not (fiche.taches_principales or '').strip():
        manquants.append("Section 2 — Poste et risques : tâches principales")
    if not fiche.antecedents_renseignes:
        manquants.append("Section 3 — Antécédents : enregistrez la section "
                         "(même si aucun antécédent ne s'applique)")
    if fiche.etat_general_normal is None:
        manquants.append("Section 4 — Examen clinique : état général")
    # Section 5 (examens complémentaires) : FACULTATIVE — ni examen demandé, ni
    # synthèse ne sont exigés pour valider la fiche.
    if fiche.parcours == 'TRAVAIL':
        if not (fiche.decision_travail or '').strip():
            manquants.append("Section 6 — Conclusion : décision de médecine du travail")
    else:
        if not fiche.aptitude:
            manquants.append("Section 6 — Synthèse : conclusion d'aptitude")
        if (fiche.aptitude == 'APTE_RESTRICTIONS'
                and not (fiche.restrictions or '').strip()):
            manquants.append("Section 6 — Synthèse : restrictions / aménagements")

    passage = fiche.passage or _passage_aptitude(consultation)
    if (_motif_exige_precision(passage.motif if passage else None)
            and not (passage.motif_precision or '').strip()):
        manquants.append("Section 1 — Identification : précision du motif « Autre »")

    if manquants:
        return JsonResponse({
            'error': "La fiche ne peut pas être validée. À corriger : "
                     + " ; ".join(manquants) + "."
        }, status=400, safe=False)

    fiche.valide_par = request.user
    fiche.date_validation = timezone.now()
    fiche.save(update_fields=['valide_par', 'date_validation', 'updated_at'])
    return JsonResponse({
        'ok': True,
        'message': "La fiche a été validée avec succès.",
        'date_validation': fiche.date_validation.strftime('%d/%m/%Y %H:%M'),
    }, safe=False)
