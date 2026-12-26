# -*- coding: utf-8 -*-
"""
Traitements infirmiers ambulatoires (affectés à une infirmière).

- TraitementInfirmier : soin/traitement affecté à une infirmière (créé
  automatiquement quand une consultation est affectée à une infirmière).
- ObservationInfirmiere : ce que l'infirmière a réellement effectué.

Sécurité BACKEND : une infirmière VOIT les traitements / observations du
service, mais ne peut enregistrer un soin que sur ses propres affectations.
"""
from django.db.models import Q
from django.shortcuts import render
from django.http import JsonResponse
from django.utils import timezone
from django.contrib.auth.decorators import login_required
from datetime import datetime

from parametrage.models import succursales_accessibles

from .models import TraitementInfirmier, ObservationInfirmiere, Medecin


def _dans_perimetre(user, objet):
    """Lecture autorisée dans la succursale/ société du compte."""
    if user.is_superuser:
        return True
    if not getattr(user, 'surcu_id', None):
        return False
    return (objet.sirccussal_id is None
            or objet.sirccussal_id in set(
                succursales_accessibles(user).values_list('pk', flat=True)))


def _est_infirmiere(user):
    """Rôle infirmière (affectation INFIRMIER)."""
    if not user or not user.is_authenticated:
        return False
    return user.is_superuser or user.affectation.filter(location='INFIRMIER').exists()


@login_required
def traitements_infirmiers(request):
    """Page de l'infirmière : onglet Traitements + onglet Mes soins réalisés.

    Filtrage BACKEND : l'infirmière ne reçoit que ses propres traitements /
    observations - jamais une liste complète à filtrer côté frontend.
    """
    tr_qs = TraitementInfirmier.objects.select_related(
        'consultation', 'consultation__patient',
        'consultation__patient__service_soin', 'consultation__medecin',
        'infirmiere')
    ob_qs = ObservationInfirmiere.objects.select_related(
        'traitement', 'traitement__consultation',
        'traitement__consultation__patient',
        'traitement__consultation__patient__service_soin')

    if request.user.is_superuser:
        traitements = tr_qs
        observations = ob_qs
    elif request.user.affectation.filter(location='INFIRMIER').exists():
        # LECTURE COLLECTIVE DU SERVICE : les colonnes « Infirmière » restent
        # affichées et permettent d'identifier l'auteur de chaque opération.
        if request.user.surcu_id:
            perimetre = (Q(sirccussal__in=succursales_accessibles(request.user))
                         | Q(sirccussal__isnull=True))
            traitements = tr_qs.filter(
                perimetre, infirmiere__isnull=False)
            observations = ob_qs.filter(
                perimetre, infirmiere__isnull=False)
        else:
            traitements = tr_qs.none()
            observations = ob_qs.none()
    else:
        traitements = tr_qs.none()
        observations = ob_qs.none()

    # Filtre backend : un traitement n'est remis à l'infirmier que lorsque la
    # venue est prête (triage confirmé et facturation autorisée/non requise).
    from .facturation import consultation_prete_pour_destination
    traitements = [t for t in traitements.prefetch_related(
        'consultation__passages__factures').order_by('-id')
        if consultation_prete_pour_destination(t.consultation)]
    ids_valides = {t.id for t in traitements}
    observations = [o for o in observations.select_related(
        'traitement__consultation').order_by('-date_soin', '-id')
        if o.traitement_id in ids_valides]
    return render(request, 'traitements_infirmiers.html', {
        'liste_traitements': traitements,
        'liste_observations': observations,
    })


@login_required
def traitement_infirmier_detail(request):
    """GET ?id= -> détail JSON d'un TraitementInfirmier (+ observations).

    Sécurité backend : seule l'infirmière affectée (ou un superuser) y accède.
    """
    try:
        if not _est_infirmiere(request.user):
            return JsonResponse({'error': 'Accès réservé au service infirmier.'},
                                status=403, safe=False)
        t = TraitementInfirmier.objects.select_related(
            'consultation', 'consultation__patient',
            'consultation__patient__service_soin', 'consultation__medecin',
            'infirmiere').filter(id=request.GET.get('id')).first()
        if not t:
            return JsonResponse({'error': 'Traitement introuvable.'}, status=404, safe=False)
        if not _dans_perimetre(request.user, t):
            return JsonResponse({'error': 'Accès refusé : ce traitement est hors de votre périmètre.'},
                                status=403, safe=False)
        from .facturation import consultation_prete_pour_destination
        if not consultation_prete_pour_destination(t.consultation):
            return JsonResponse({'error': 'Prise en charge en attente de validation de la facturation.'},
                                status=403, safe=False)

        p = t.consultation.patient if t.consultation and t.consultation.patient else None
        svc = p.service_soin if p else None
        naissance = (p.date_nais or '') if p else ''
        age = ''
        if naissance:
            try:
                y, m, d = (int(x) for x in str(naissance).split('-'))
                today = timezone.now().date()
                a = today.year - y - ((today.month, today.day) < (m, d))
                age = f'{a} ans' if a >= 0 else ''
            except Exception:
                age = ''

        observations = [
            {
                'id': o.id,
                'soin_effectue': o.soin_effectue or '',
                'dose': o.dose or '',
                'observation': o.observation or '',
                'remarque': o.remarque or '',
                'resultat': o.get_resultat_display() or '',
                'date_soin': o.date_soin.strftime('%d/%m/%Y %H:%M') if o.date_soin else '',
                'infirmiere': (o.infirmiere.get_full_name() or o.infirmiere.username) if o.infirmiere else '',
            }
            for o in t.observations.select_related('infirmiere').order_by('-date_soin')
        ]

        return JsonResponse({
            'id': t.id,
            'consultation': t.consultation.numeFiche if t.consultation else '',
            'patient': p.nom if p else '',
            'date_nais': naissance,
            'age': age,
            'service_soin': svc.designation if svc else '',
            'traitement': t.traitement or '',
            'statut': t.get_statut_display() or t.statut,
            'medecin': (t.consultation.medecin.Nom) if t.consultation and t.consultation.medecin else '',
            'infirmiere': (t.infirmiere.get_full_name() or t.infirmiere.username) if t.infirmiere else '',
            'date_creation': t.created_at.strftime('%d/%m/%Y %H:%M') if t.created_at else '',
            'date_prise_en_charge': t.date_prise_en_charge.strftime('%d/%m/%Y %H:%M') if t.date_prise_en_charge else '',
            'date_finalisation': t.date_finalisation.strftime('%d/%m/%Y %H:%M') if t.date_finalisation else '',
            'observations': observations,
        }, safe=False)
    except Exception as e:
        return JsonResponse({'error': str(e)}, safe=False)


@login_required
def observation_infirmiere_enregistrer(request):
    """POST -> enregistre une observation/soin sur un TraitementInfirmier.

    Sécurité backend : seuls un superuser ou une infirmière ayant réellement le
    rôle peuvent enregistrer, et uniquement sur UN de ses propres traitements.
    """
    if request.method != 'POST':
        return JsonResponse({'error': 'Méthode non autorisée.'}, status=405, safe=False)
    if not _est_infirmiere(request.user):
        return JsonResponse({'error': 'Seule une infirmière peut enregistrer des soins.'},
                            status=403, safe=False)

    t = TraitementInfirmier.objects.select_related('consultation').filter(
        id=request.POST.get('traitement_id')).first()
    if not t:
        return JsonResponse({'error': 'Traitement introuvable.'}, status=404, safe=False)
    if t.consultation is None:
        return JsonResponse({'error': 'Consultation associée introuvable.'}, status=404, safe=False)
    if not request.user.is_superuser and t.infirmiere_id != request.user.id:
        return JsonResponse({'error': 'Accès refusé : ce traitement ne vous est pas affecté.'},
                            status=403, safe=False)
    from .facturation import consultation_prete_pour_destination
    if not consultation_prete_pour_destination(t.consultation):
        return JsonResponse({'error': 'Prise en charge en attente de validation de la facturation.'},
                            status=403, safe=False)

    def _txt(field):
        return (request.POST.get(field) or '').strip()

    date_soin = timezone.now()
    raw_date = (request.POST.get('date_soin') or '').strip()
    if raw_date:
        try:
            date_soin = timezone.make_aware(datetime.fromisoformat(raw_date.replace('Z', '')))
        except Exception:
            date_soin = timezone.now()

    obs = ObservationInfirmiere.objects.create(
        traitement=t,
        infirmiere=request.user,
        soin_effectue=_txt('soin_effectue'),
        dose=_txt('dose'),
        observation=_txt('observation'),
        remarque=_txt('remarque'),
        resultat=_txt('resultat') or None,
        date_soin=date_soin,
        user_id=request.user.id,
        sirccussal=request.user.surcu or t.sirccussal,
    )

    # Mise à jour du statut du traitement selon la logique métier.
    now = timezone.now()
    if obs.resultat == 'REALISE':
        t.statut = 'TERMINE'
        t.date_finalisation = now
    else:
        t.statut = 'EN_COURS'
        if not t.date_prise_en_charge:
            t.date_prise_en_charge = now
    t.save(update_fields=['statut', 'date_prise_en_charge', 'date_finalisation'])

    return JsonResponse({'message': 'Soin enregistré avec succès.', 'id': obs.id}, safe=False)
