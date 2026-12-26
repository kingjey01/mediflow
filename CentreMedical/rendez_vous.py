# -*- coding: utf-8 -*-
"""RÈGLES ET CONTEXTE DU SYSTÈME DE RENDEZ-VOUS (tâche rendez-vous).

Un seul modèle (`RendezVous`) alimente les trois interfaces : le traitement de
consultation, l'espace Rendez-vous du médecin et l'onglet de la réception /
triage. Les quotas sont calculés ICI, jamais dans le JavaScript : une valeur
affichée ne doit pas pouvoir être contournée par un appel direct.

Le quota effectif d'un praticien suit l'héritage suivant :

    Medecin.daily_quota  (> 0)          -> quota propre du médecin
    Sirccussal.quota_rendez_vous_defaut -> quota de la succursale
    20                                  -> valeur de sécurité

Les rendez-vous ANNULÉS ne comptent pas. Les rendez-vous honorés et non honorés
consomment, eux, la place : ils ont bien été attribués à cette date.
"""
from datetime import datetime, timedelta

from django.db.models import Count, Q
from django.utils import timezone

from parametrage.models import filtrer_par_societe, succursales_accessibles

from .models import (Consultation, ConsultationEtape, Medecin, MotifPassage,
                     Patient, RendezVous, ServiceSoin, STATUTS_RENDEZ_VOUS,
                     STATUTS_RENDEZ_VOUS_ACTIFS)


# ─────────────────────────────────────────────────────────────────────────────
# PÉRIMÈTRE
# ─────────────────────────────────────────────────────────────────────────────

def scope_rendez_vous(user):
    """Rendez-vous visibles par `user`, dans le périmètre société/succursale.

    Même règle que les catalogues : la société décide, et un compte sans
    succursale ne voit rien. Le superutilisateur garde la vue globale.
    """
    qs = RendezVous.objects.all()
    if user is None or not getattr(user, 'is_authenticated', False):
        return qs.none()
    if getattr(user, 'is_superuser', False):
        return qs
    if not getattr(user, 'surcu_id', None):
        return qs.none()
    return qs.filter(sirccussal__in=succursales_accessibles(user))


def medecins_accessibles(user):
    """Praticiens internes et actifs du périmètre, pour les quotas et les choix."""
    qs = (Medecin.objects.filter(statue=True).internes()
          .select_related('sirccussal').order_by('Nom'))
    if user is None or not getattr(user, 'is_authenticated', False):
        return qs.none()
    if getattr(user, 'is_superuser', False):
        return qs
    if not getattr(user, 'surcu_id', None):
        return qs.none()
    return qs.filter(sirccussal__in=succursales_accessibles(user))


def patients_accessibles(user):
    """Patients du périmètre pour le sélecteur facultatif du rendez-vous."""
    return (Patient.objects.for_user_sirccussal(user)
            .select_related('categorie_malade')
            .order_by('nom'))


def consultations_ouvertes_accessibles(user):
    """Consultations encore ouvertes, pour rattacher un rendez-vous existant."""
    qs = (Consultation.objects.filter(statut='EN_COURS')
          .select_related('patient', 'medecin', 'service_soin')
          .order_by('-created_at'))
    if user is None or not getattr(user, 'is_authenticated', False):
        return qs.none()
    if getattr(user, 'is_superuser', False):
        return qs
    if not getattr(user, 'surcu_id', None):
        return qs.none()
    return qs.filter(sirccussal__in=succursales_accessibles(user))


# ─────────────────────────────────────────────────────────────────────────────
# QUOTAS
# ─────────────────────────────────────────────────────────────────────────────

def quota_du_medecin(medecin):
    """Quota journalier effectif : médecin, puis succursale, puis 20."""
    if medecin is None:
        return 0
    if medecin.daily_quota:
        return int(medecin.daily_quota)
    succursale = medecin.sirccussal
    if succursale and succursale.quota_rendez_vous_defaut:
        return int(succursale.quota_rendez_vous_defaut)
    return 20


def compter_rendez_vous(medecin, date_rdv, exclure_id=None):
    """Rendez-vous ACTIFS du médecin à cette date, sans double comptage."""
    if medecin is None or date_rdv is None:
        return 0
    qs = RendezVous.objects.filter(
        medecin=medecin,
        date_rdv=date_rdv,
        statut__in=STATUTS_RENDEZ_VOUS_ACTIFS,
    )
    if exclure_id:
        qs = qs.exclude(pk=exclure_id)
    return qs.values('pk').distinct().count()


def etat_quota(medecin, date_rdv, exclure_id=None):
    """Dict prêt à afficher : quota, attribués, restants, état."""
    quota = quota_du_medecin(medecin)
    attribues = compter_rendez_vous(medecin, date_rdv, exclure_id=exclure_id)
    restants = max(0, quota - attribues)
    return {
        'medecin': medecin,
        'quota': quota,
        'attribues': attribues,
        'restants': restants,
        'atteint': restants <= 0,
    }


def verifier_quota(medecin, date_rdv, exclure_id=None):
    """(ok, message, etat). Le message est celui attendu par le cahier des charges."""
    etat = etat_quota(medecin, date_rdv, exclure_id=exclure_id)
    if etat['atteint']:
        message = (
            "Le quota journalier de ce médecin est atteint pour cette date. "
            "Il a déjà reçu %(attribues)s rendez-vous sur %(quota)s autorisé(s). "
            "Veuillez sélectionner une autre date."
            % {'attribues': etat['attribues'], 'quota': etat['quota']}
        )
        return False, message, etat
    return True, '', etat


# ─────────────────────────────────────────────────────────────────────────────
# ÉTAPES
# ─────────────────────────────────────────────────────────────────────────────

def etape_courante(consultation):
    """Étape réellement en cours : première non terminée, sinon la dernière."""
    if consultation is None:
        return None
    qs = (ConsultationEtape.objects.filter(consultation=consultation)
          .select_related('etape').order_by('ordre', 'id'))
    return qs.exclude(statut='TERMINEE').first() or qs.last()


def libelle_etape(etape):
    if etape is None:
        return ''
    if etape.etape_id and etape.etape:
        return etape.etape.designation or ('Étape %s' % etape.ordre)
    return 'Étape %s' % etape.ordre


# ─────────────────────────────────────────────────────────────────────────────
# FILTRES ET CONTEXTE D'ÉCRAN
# ─────────────────────────────────────────────────────────────────────────────

def _date_param(valeur):
    brut = (valeur or '').strip()
    try:
        return datetime.strptime(brut, '%Y-%m-%d').date()
    except (ValueError, TypeError):
        return None


def filtrer_rendez_vous(qs, params):
    """Applique les filtres communs à l'écran et à l'endpoint DataTables."""
    date_debut = _date_param(params.get('date_debut'))
    date_fin = _date_param(params.get('date_fin'))
    if date_debut:
        qs = qs.filter(date_rdv__gte=date_debut)
    if date_fin:
        qs = qs.filter(date_rdv__lte=date_fin)
    patient_id = (params.get('patient') or '').strip()
    # Les paramètres de la page (recherche libre, filtres) sont réinjectés
    # dans l'AJAX DataTables. Un identifiant non numérique ne doit jamais
    # provoquer une erreur 500 : il est simplement ignoré.
    if patient_id:
        try:
            qs = qs.filter(patient_id=int(patient_id))
        except (TypeError, ValueError):
            pass
    medecin_id = (params.get('medecin') or '').strip()
    if medecin_id:
        try:
            qs = qs.filter(medecin_id=int(medecin_id))
        except (TypeError, ValueError):
            pass
    statut = (params.get('statut') or '').strip()
    if statut:
        qs = qs.filter(statut=statut)
    motif = (params.get('motif') or '').strip()
    if motif:
        qs = qs.filter(motif__icontains=motif)
    recherche = (params.get('search[value]')
                 or params.get('q')
                 or params.get('search') or '').strip()
    if recherche:
        q = (Q(patient__nom__icontains=recherche)
             | Q(motif__icontains=recherche)
             | Q(etape_libelle__icontains=recherche)
             | Q(medecin__Nom__icontains=recherche))
        if recherche.isdigit():
            q |= Q(consultation_id=int(recherche)) | Q(pk=int(recherche))
        qs = qs.filter(q)
    return qs


def quotas_du_jour(user, date_rdv):
    """État des quotas de TOUS les médecins visibles pour une date, en 2 requêtes."""
    medecins = list(medecins_accessibles(user))
    ids = [m.id for m in medecins]
    compteurs = dict(
        RendezVous.objects
        .filter(medecin_id__in=ids, date_rdv=date_rdv,
                statut__in=STATUTS_RENDEZ_VOUS_ACTIFS)
        .values_list('medecin_id')
        .annotate(n=Count('id'))
    )
    lignes = []
    for medecin in medecins:
        quota = quota_du_medecin(medecin)
        attribues = compteurs.get(medecin.id, 0)
        restants = max(0, quota - attribues)
        lignes.append({
            'medecin': medecin,
            'quota': quota,
            'attribues': attribues,
            'restants': restants,
            'atteint': restants <= 0,
        })
    return lignes


def construire_contexte_rendez_vous(request):
    """Contexte partagé par la page autonome et l'onglet réception/triage."""
    base = (scope_rendez_vous(request.user)
            .select_related('patient', 'consultation', 'medecin',
                            'etape', 'etape__etape'))
    qs = filtrer_rendez_vous(base, request.GET)

    aujourd_hui = timezone.localdate()
    stats = {
        'total': qs.count(),
        'jour': qs.filter(date_rdv=aujourd_hui).count(),
        'a_venir': qs.filter(date_rdv__gt=aujourd_hui).count(),
        'passes': qs.filter(date_rdv__lt=aujourd_hui).count(),
        # États réellement enregistrés : le projet ne disposait d'aucun
        # workflow de rendez-vous avant cette tâche, ils sont donc affichés
        # sans en inventer d'autres.
        'honores': qs.filter(statut='HONORE').count(),
        'annules': qs.filter(statut='ANNULE').count(),
        'non_honores': qs.filter(statut='NON_HONORE').count(),
    }
    par_medecin = list(
        qs.values('medecin__id', 'medecin__Nom')
        .annotate(n=Count('id'))
        .order_by('-n')[:20]
    )
    for ligne in par_medecin:
        ligne['nom'] = ligne.pop('medecin__Nom') or 'Sans médecin'
        ligne['medecin_id'] = ligne.pop('medecin__id')

    date_quota = (_date_param(request.GET.get('date_quota'))
                  or _date_param(request.GET.get('date_debut'))
                  or aujourd_hui)

    return {
        'stats_rdv': stats,
        'rdv_par_medecin': par_medecin,
        'quotas_rdv': quotas_du_jour(request.user, date_quota),
        'date_quota': date_quota,
        'medecins_rdv': medecins_accessibles(request.user),
        'patients_rdv': patients_accessibles(request.user),
        'consultations_rdv': consultations_ouvertes_accessibles(request.user)[:500],
        'motifs_rdv': (filtrer_par_societe(
            MotifPassage.objects.filter(actif=True), request.user)
            .order_by('ordre', 'designation')),
        'services_rdv': (filtrer_par_societe(
            ServiceSoin.objects.filter(actif=True), request.user)
            .order_by('designation')),
        'statuts_rdv': STATUTS_RENDEZ_VOUS,
        'filtres_rdv': {
            'date_debut': request.GET.get('date_debut', ''),
            'date_fin': request.GET.get('date_fin', ''),
            'patient': request.GET.get('patient', ''),
            'medecin': request.GET.get('medecin', ''),
            'statut': request.GET.get('statut', ''),
            'motif': request.GET.get('motif', ''),
        },
    }
