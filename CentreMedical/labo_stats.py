# -*- coding: utf-8 -*-
"""TABLEAU DE BORD STATISTIQUE DU LABORATOIRE (tâche 159).

Le laboratoire a son PROPRE tableau de bord : il ne relit ni ne modifie les
statistiques de la réception. Toutes les valeurs viennent des enregistrements
réels (`ExamEffectuez`, `ResultatPatient`, `Examens`, `ServiceSoin`).

DISTINCTIONS DU WORKFLOW (aucun statut inventé) :

  * `DEMANDE` sans résultat      -> en attente ;
  * `EN_COURS` sans résultat     -> analyse commencée, pas terminée ;
  * résultat enregistré          -> examen EFFECTUÉ (l'analyse a produit un
                                    résultat), qu'il soit validé ou non ;
  * `EN_COURS` avec résultat     -> résultat en attente de validation ;
  * `REALISE` avec résultat      -> résultat disponible (validé) ;
  * motif `EXAMEN_ANNULE`        -> annulé, jamais compté comme effectué.

Un examen n'est compté qu'UNE fois : les agrégats utilisent `distinct` et les
jointures sur les résultats sont dédoublonnées.
"""
from datetime import datetime, timedelta

from django.contrib.auth.decorators import login_required
from django.db.models import Count, F, Prefetch, Q
from django.db.models.functions import Coalesce, TruncDate, TruncMonth, TruncWeek
from django.http import HttpResponse
from django.utils import timezone

from parametrage.models import CustomUser, filtrer_par_societe

from .models import (ExamEffectuez, MOTIFS_NON_REALISE, ResultatPatient,
                     ServiceSoin, TypeExamen, est_medecin_superviseur)
from .views import (_filtrer_famille_examen, _filtrer_succursale_examens,
                    famille_du_poste)
from .service_reports import resume_financier

MOTIF_ANNULE = 'EXAMEN_ANNULE'
LIBELLES_STATUT = {
    'DEMANDE': 'Demandé',
    'EN_COURS': 'En cours',
    'REALISE': 'Réalisé',
}


def _date_param(valeur):
    brut = (valeur or '').strip()
    try:
        return datetime.strptime(brut, '%Y-%m-%d').date()
    except ValueError:
        return None


def bornes_periode(request):
    """(periode, debut, fin, libelle) selon les filtres."""
    auj = timezone.localdate()
    periode = (request.GET.get('periode') or 'aujourdhui').strip()
    if periode == 'hier':
        debut = fin = auj - timedelta(days=1)
    elif periode == 'semaine':
        debut = auj - timedelta(days=auj.weekday())
        fin = auj
    elif periode == 'mois':
        debut, fin = auj.replace(day=1), auj
    elif periode == 'annee':
        debut, fin = auj.replace(month=1, day=1), auj
    elif periode == 'personnalise':
        debut = _date_param(request.GET.get('date_debut'))
        fin = _date_param(request.GET.get('date_fin'))
        if debut is None and fin is None:
            debut = fin = auj
        elif debut is None:
            debut = fin
        elif fin is None:
            fin = debut
        if debut > fin:
            debut, fin = fin, debut
    else:
        periode = 'aujourdhui'
        debut = fin = auj
    if debut == fin:
        libelle = 'le %s' % debut.strftime('%d/%m/%Y')
    else:
        libelle = 'du %s au %s' % (debut.strftime('%d/%m/%Y'),
                                   fin.strftime('%d/%m/%Y'))
    return periode, debut, fin, libelle


def _granularite(debut, fin):
    jours = (fin - debut).days + 1
    if jours <= 31:
        return 'jour'
    if jours <= 180:
        return 'semaine'
    return 'mois'


def _libelle_bucket(valeur, granularite):
    if granularite == 'jour':
        return valeur.strftime('%d/%m')
    if granularite == 'semaine':
        return 'Semaine du %s' % valeur.strftime('%d/%m')
    return valeur.strftime('%m/%Y')


def _serie(qs, champ, granularite):
    trunc = {'jour': TruncDate, 'semaine': TruncWeek,
             'mois': TruncMonth}[granularite]
    lignes = (qs.annotate(bucket=trunc(champ)).values('bucket')
              .annotate(n=Count('id', distinct=True)).order_by('bucket'))
    return {ligne['bucket'].isoformat(): ligne['n']
            for ligne in lignes if ligne['bucket']}


def _scope(request):
    qs = (ExamEffectuez.objects
          .select_related('patient', 'examen', 'examen__type',
                          'consultation', 'consultation__service_soin',
                          'valide_par'))
    qs = _filtrer_succursale_examens(qs, request.user)
    qs = _filtrer_famille_examen(qs, 'LABORATOIRE')
    # Même règle que la liste « Examens demandés » : un examen non autorisé
    # financièrement n'est pas compté comme disponible au laboratoire.
    return qs.filter(financier_autorise=True)


def construire_labo_stats(request):
    """Tout le contexte du tableau de bord — aucune écriture."""
    base = _scope(request)

    # OPTIONS : calculées sur le périmètre métier AVANT les filtres, pour
    # qu'une option ne disparaisse pas parce qu'on l'a déjà choisie.
    categorie_ids = (base.exclude(examen__type__isnull=True)
                     .values_list('examen__type_id', flat=True).distinct())
    service_ids = (base.exclude(consultation__service_soin__isnull=True)
                   .values_list('consultation__service_soin_id',
                                flat=True).distinct())
    utilisateur_ids = set(
        base.exclude(valide_par__isnull=True)
        .values_list('valide_par_id', flat=True).distinct())
    utilisateur_ids |= set(
        ResultatPatient.objects.filter(examEffect__in=base,
                                       user__isnull=False)
        .values_list('user_id', flat=True).distinct())
    categories = (filtrer_par_societe(
        TypeExamen.objects.filter(id__in=categorie_ids,
                                  famille='LABORATOIRE'), request.user)
        .order_by('designation'))
    services = ServiceSoin.objects.filter(id__in=service_ids).order_by(
        'designation')
    utilisateurs = CustomUser.objects.filter(id__in=utilisateur_ids).order_by(
        'first_name', 'last_name', 'username')

    periode, debut, fin, periode_libelle = bornes_periode(request)
    granularite = _granularite(debut, fin)

    categorie_id = request.GET.get('categorie') or ''
    service_id = request.GET.get('service') or ''
    utilisateur_id = request.GET.get('utilisateur') or ''

    def appliquer_filtres(qs):
        if categorie_id:
            qs = qs.filter(examen__type_id=categorie_id)
        if service_id:
            qs = qs.filter(consultation__service_soin_id=service_id)
        if utilisateur_id:
            qs = qs.filter(
                Q(valide_par_id=utilisateur_id)
                | Q(resultatpatient__user_id=utilisateur_id)).distinct()
        return qs

    base_filtree = appliquer_filtres(base)

    def plage(qs, champ):
        return qs.filter(**{
            '%s__date__gte' % champ: debut,
            '%s__date__lte' % champ: fin,
        })

    jour = (base_filtree.filter(created_at__date=timezone.localdate())
            .distinct())
    demandes = plage(base_filtree, 'created_at').distinct()
    effectues_qs = (plage(base_filtree.filter(resultatpatient__isnull=False),
                          'resultatpatient__created_at')
                    .exclude(motif_non_realise=MOTIF_ANNULE).distinct())
    en_attente = (plage(base_filtree.filter(
        statut='DEMANDE', resultatpatient__isnull=True), 'created_at')
        .distinct())
    en_cours = (plage(base_filtree.filter(
        statut='EN_COURS', resultatpatient__isnull=True), 'created_at')
        .distinct())
    disponibles = (base_filtree.filter(
        statut='REALISE', resultatpatient__isnull=False)
        .exclude(motif_non_realise=MOTIF_ANNULE))
    disponibles = plage(disponibles, 'date_validation').distinct()
    validation = (plage(base_filtree.filter(
        statut='EN_COURS', resultatpatient__isnull=False),
        'resultatpatient__created_at').distinct())
    annules = (base_filtree.filter(motif_non_realise=MOTIF_ANNULE)
               .filter(Q(date_validation__date__gte=debut,
                         date_validation__date__lte=fin)
                       | Q(date_validation__isnull=True,
                           created_at__date__gte=debut,
                           created_at__date__lte=fin))
               .distinct())

    cartes = {
        'jour': jour.count(),
        'demandes': demandes.count(),
        'effectues': effectues_qs.count(),
        'en_attente': en_attente.count(),
        'en_cours': en_cours.count(),
        'disponibles': disponibles.count(),
        'validation': validation.count(),
        'annules': annules.count(),
    }

    # ── ÉVOLUTION ─────────────────────────────────────────────────────────
    serie_demandes = _serie(demandes, 'created_at', granularite)
    serie_effectues = _serie(effectues_qs, 'resultatpatient__created_at',
                             granularite)
    cles = sorted(set(serie_demandes) | set(serie_effectues))
    evolution = {
        'labels': [_libelle_bucket(datetime.fromisoformat(cle).date(),
                                   granularite) for cle in cles],
        'demandes': [serie_demandes.get(cle, 0) for cle in cles],
        'effectues': [serie_effectues.get(cle, 0) for cle in cles],
        'granularite': granularite,
    }

    # ── RÉPARTITION PAR STATUT ────────────────────────────────────────────
    # « Effectués » inclut les résultats en attente ET validés : c'est ce que
    # distingue le workflow actuel (EN_COURS avec résultat / REALISE).
    statuts = {
        'labels': ['En attente', 'En cours', 'Effectués',
                   'Résultats disponibles', 'Attente de validation',
                   'Annulés'],
        'valeurs': [cartes['en_attente'], cartes['en_cours'],
                    cartes['effectues'], cartes['disponibles'],
                    cartes['validation'], cartes['annules']],
    }

    # ── CATÉGORIES ET SERVICES ────────────────────────────────────────────
    par_categorie = list(
        demandes.values('examen__type__designation')
        .annotate(n=Count('id', distinct=True)).order_by('-n')[:10])
    par_service = list(
        demandes.values('consultation__service_soin__designation')
        .annotate(n=Count('id', distinct=True)).order_by('-n')[:10])

    categories_chart = {
        'labels': [l['examen__type__designation'] or 'Non classé'
                   for l in par_categorie],
        'valeurs': [l['n'] for l in par_categorie],
    }
    services_chart = {
        'labels': [l['consultation__service_soin__designation']
                   or 'Non renseigné' for l in par_service],
        'valeurs': [l['n'] for l in par_service],
    }

    # ── CLASSEMENTS ───────────────────────────────────────────────────────
    top_demandes = list(
        demandes.exclude(examen__isnull=True)
        .values('examen__examen')
        .annotate(n=Count('id', distinct=True)).order_by('-n')[:10])
    top_effectues = list(
        effectues_qs.exclude(examen__isnull=True)
        .values('examen__examen')
        .annotate(n=Count('id', distinct=True)).order_by('-n')[:10])
    activite = list(
        effectues_qs.annotate(
            lab_user=Coalesce(F('resultatpatient__user_id'),
                              F('valide_par_id')))
        .values('lab_user')
        .annotate(n=Count('id', distinct=True)).order_by('-n')[:10])
    noms_users = {u.id: (u.get_full_name() or u.username)
                  for u in CustomUser.objects.filter(
                      id__in=[l['lab_user'] for l in activite
                              if l['lab_user']])}

    # ── DÉTAIL D'UNE CARTE ────────────────────────────────────────────────
    detail_code = (request.GET.get('detail') or '').strip()
    details = {
        'jour': jour,
        'demandes': demandes,
        'effectues': effectues_qs,
        'en_attente': en_attente,
        'en_cours': en_cours,
        'disponibles': disponibles,
        'validation': validation,
        'annules': annules,
    }
    detail_qs = details.get(detail_code)
    detail_rows = []
    detail_titre = ''
    if detail_qs is not None:
        detail_qs = (detail_qs
                     .select_related('patient', 'examen', 'examen__type',
                                     'consultation',
                                     'consultation__service_soin',
                                     'valide_par')
                     .prefetch_related(Prefetch(
                         'resultatpatient_set',
                         queryset=ResultatPatient.objects
                         .select_related('user').order_by('-created_at')))
                     .order_by('created_at', 'id'))
        for examen in detail_qs:
            resultat = next(iter(examen.resultatpatient_set.all()), None)
            agent = (resultat.user if resultat and resultat.user
                     else examen.valide_par)
            detail_rows.append({
                'patient': examen.patient.nom if examen.patient else '—',
                'examen': (examen.examen.examen if examen.examen else '—'),
                'categorie': (examen.examen.type.designation
                              if examen.examen and examen.examen.type
                              else '—'),
                'service': (examen.consultation.service_soin.designation
                            if examen.consultation
                            and examen.consultation.service_soin else '—'),
                'date_demande': (timezone.localtime(examen.created_at)
                                 .strftime('%d/%m/%Y %H:%M')
                                 if examen.created_at else '—'),
                'statut': LIBELLES_STATUT.get(examen.statut,
                                              examen.statut or '—'),
                'motif': (dict(MOTIFS_NON_REALISE)
                          .get(examen.motif_non_realise, '')
                          if examen.motif_non_realise else ''),
                'date_validation': (
                    timezone.localtime(examen.date_validation)
                    .strftime('%d/%m/%Y %H:%M')
                    if examen.date_validation else '—'),
                'agent': (agent.get_full_name() or agent.username
                          if agent else '—'),
                'resultat': (resultat.resultat if resultat else '') or '',
            })
        detail_titre = {
            'jour': 'Examens du jour',
            'demandes': 'Examens demandés',
            'effectues': 'Examens effectués',
            'en_attente': 'Examens en attente',
            'en_cours': 'Examens en cours',
            'disponibles': 'Résultats disponibles',
            'validation': 'Résultats en attente de validation',
            'annules': 'Examens annulés',
        }.get(detail_code, '')

    # `QueryDict.urlencode()` — et non `dict(request.GET)` : ce dernier rend
    # des LISTES (`{'periode': ['annee']}`), que `urlencode` transforme en
    # "periode=['annee']". Le filtre recevait alors la chaîne "['']" et Django
    # levait « Field 'id' expected a number ».
    # ── VUE FINANCIÈRE ────────────────────────────────────────────────────
    # Même source que le rapport de service : les examens effectués de la
    # période et de tous les filtres déjà appliqués.
    finance = resume_financier(effectues_qs, debut, fin)

    params = request.GET.copy()
    params.pop('detail', None)
    return {
        'periode': periode,
        'periode_libelle': periode_libelle,
        'debut': debut,
        'fin': fin,
        'granularite': granularite,
        'categories': categories,
        'services': services,
        'utilisateurs': utilisateurs,
        'categorie_id': categorie_id,
        'service_id': service_id,
        'utilisateur_id': utilisateur_id,
        'cartes': cartes,
        'evolution': evolution,
        'statuts': statuts,
        'categories_chart': categories_chart,
        'services_chart': services_chart,
        'top_demandes': top_demandes,
        'top_effectues': top_effectues,
        'top_services': par_service,
        'activite_users': [
            {'nom': noms_users.get(l['lab_user'], 'Non attribué'),
             'n': l['n']} for l in activite],
        'detail_code': detail_code,
        'detail_titre': detail_titre,
        'detail_rows': detail_rows,
        'detail_total': len(detail_rows),
        'finance_labo': finance,
        'query_string': params.urlencode(),
    }


@login_required
def labo_rapport(request):
    """PDF de synthèse du tableau de bord — SYSTÈME DE RAPPORTS COMMUN.

    L'en-tête, le logo, le pied de page et le cachet sont ceux de
    `rapport_theme` / `report_logo`, comme pour les autres rapports. Aucune
    page HTML d'impression parallèle n'est créée : le bouton ouvre ce PDF.
    """
    # TÂCHE 160 — le médecin superviseur imprime le tableau de bord du
    # laboratoire depuis la supervision des services, en LECTURE SEULE, sans
    # ouvrir une session LABORATOIRE. Ses autres accès restent inchangés.
    autorise = (famille_du_poste(request) == 'LABORATOIRE'
                or request.user.is_superuser
                or est_medecin_superviseur(request.user))
    if not autorise:
        return HttpResponse("Le rapport est réservé au poste LABORATOIRE.",
                            status=403,
                            content_type='text/plain; charset=utf-8')

    contexte = construire_labo_stats(request)
    from .labo_stats_report import generer_rapport_pdf
    pdf = generer_rapport_pdf(contexte, request)
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = (
        'inline; filename="rapport_statistique_laboratoire.pdf"')
    return response
