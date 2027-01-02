# -*- coding: utf-8 -*-
"""Interface de facturation centralisée Mediflow."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q, Sum
from django.db.models.functions import Coalesce
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.template.loader import render_to_string

from parametrage.models import succursales_accessibles, Flocation
from stock.contexts import session_active
from .facturation import (ajouter_prise_en_charge, annuler_facture,
                          corriger_facture, creer_facture_venue,
                          enregistrer_paiement, facturer_prestation,
                          orienter_passage, trouver_regle_tarifaire,
                          valider_paiement, valider_sans_encaisser,
                          inclure_consommation_forfait, facturer_consultation,
                          resume_consultation)
from .models import (Consultation, Facture, LigneFacture, Passage, Paiement, PrestationFacturable,
                     PriseEnCharge, RegleTarifaire, ServiceSoin, MotifPassage,
                     TypeTraitement, TYPES_REGLE_TARIFAIRE)


def _scope_factures(user):
    qs = Facture.objects.select_related(
        'patient', 'passage', 'passage__sirccussal', 'passage__service_soin',
        'passage__motif', 'service', 'motif').annotate(
            paye_usd=Coalesce(Sum('paiements__montant_usd',
                                  filter=Q(paiements__statut='CONFIRME')), 0.0),
            paye_cdf=Coalesce(Sum('paiements__montant_cdf',
                                  filter=Q(paiements__statut='CONFIRME')), 0.0))
    if getattr(user, 'is_superuser', False) or not getattr(user, 'surcu_id', None):
        return qs
    return qs.filter(Q(sirccussal__in=succursales_accessibles(user))
                     | Q(sirccussal__isnull=True))


def _peut_facturer(request):
    if request.user.is_superuser:
        return True
    return session_active(request) == 'FACTURATION'


def _passages_scope(user):
    qs = Passage.objects.select_related(
        'patient', 'service_soin', 'service_destination', 'motif',
        'sirccussal').filter(patient__isnull=False)
    if getattr(user, 'surcu_id', None) and not user.is_superuser:
        qs = qs.filter(Q(sirccussal__in=succursales_accessibles(user))
                       | Q(sirccussal__isnull=True))
    return qs


def _prestations_scope(user):
    qs = (PrestationFacturable.objects.select_related(
        'patient', 'passage', 'consultation', 'prescripteur',
        'service_origine', 'service_destination', 'examen_effectue',
        'facture').exclude(statut='ANNULEE')
        .exclude(source_type='CONSOMMATION', patient__isnull=True,
                 consultation__isnull=True))
    if getattr(user, 'surcu_id', None) and not user.is_superuser:
        qs = qs.filter(Q(sirccussal__in=succursales_accessibles(user))
                       | Q(sirccussal__isnull=True))
    return qs


def _facture_resume(facture):
    if facture is None:
        return None
    lignes = [{
        'designation': l.designation,
        'quantite': float(l.quantite or 0),
        'prix_unitaire_usd': float(l.prix_unitaire_usd or 0),
        'prix_unitaire_cdf': float(l.prix_unitaire_cdf or 0),
        'montant_usd': float(l.montant_usd or 0),
        'montant_cdf': float(l.montant_cdf or 0),
        'type_regle': l.type_regle,
        'incluse_forfait': bool(getattr(l, 'incluse_forfait', False)),
        'forfait_libelle': getattr(l, 'forfait_libelle', None) or '',
    } for l in facture.lignes.all()]
    paiements = [{
        'id': p.id, 'montant_usd': float(p.montant_usd or 0),
        'montant_cdf': float(p.montant_cdf or 0),
        'mode': p.get_mode_display(), 'statut': p.statut,
        'statut_display': p.get_statut_display(),
    } for p in facture.paiements.all().order_by('-id')]
    return {
        'id': facture.id,
        'reference': facture.reference or str(facture.id),
        'patient': facture.patient.nom if facture.patient else '—',
        'patient_id': facture.patient_id,
        'passage': getattr(getattr(facture, 'passage', None), 'numero_venue', None)
        or facture.passage_id or '—',
        'statut': facture.statut,
        'statut_display': facture.get_statut_display(),
        'total_usd': float(facture.total_usd or 0),
        'total_cdf': float(facture.total_cdf or 0),
        'reste_usd': float(facture.reste_usd or 0),
        'reste_cdf': float(facture.reste_cdf or 0),
        'lignes': lignes,
        'paiements': paiements,
        'payee': facture.statut == 'PAYEE',
        'consultation_id': facture.consultation_id or getattr(facture.passage, 'consultation_id', None) if facture.passage_id else facture.consultation_id,
    }


@login_required
def facturation_action_api(request):
    """Actions AJAX du poste de facturation, réutilisant le backend existant."""
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'message': 'Méthode non autorisée.'}, status=405)
    if not _peut_facturer(request):
        return JsonResponse({'ok': False, 'message': 'Accès refusé.'}, status=403)
    action = request.POST.get('action')
    try:
        if action == 'detail_facture':
            facture = _scope_factures(request.user).filter(
                pk=request.POST.get('facture_id')).first()
            if facture is None:
                raise ValueError('Facture introuvable.')
            return JsonResponse({'ok': True, 'facture': _facture_resume(facture)})
        if action == 'creer_venue':
            passage = _passages_scope(request.user).filter(
                pk=request.POST.get('passage_id')).first()
            if passage is None:
                raise ValueError('Venue introuvable ou non autorisée.')
            existante = passage.factures.exclude(statut='ANNULEE').order_by('-id').first()
            if existante is not None:
                return JsonResponse({'ok': True, 'message': 'Facture déjà existante.',
                                     'facture': _facture_resume(existante)})
            facture = creer_facture_venue(passage, user=request.user, etape='MANUEL')
            if facture is None:
                raise ValueError("Cette venue n'est pas facturable selon les règles de la société.")
            facture = _scope_factures(request.user).get(pk=facture.pk)
            return JsonResponse({'ok': True, 'message': 'Facture %s créée.' % (
                facture.reference or facture.id), 'facture': _facture_resume(facture)})
        if action == 'creer_prestation':
            prestation = _prestations_scope(request.user).filter(
                pk=request.POST.get('prestation_id')).first()
            if prestation is None:
                raise ValueError('Prestation introuvable ou non autorisée.')
            if prestation.incluse_forfait:
                raise ValueError("Cette consommation est déjà incluse dans un forfait.")
            if prestation.facture_id:
                facture = _scope_factures(request.user).filter(pk=prestation.facture_id).first()
                return JsonResponse({'ok': True, 'message': 'Prestation déjà facturée.',
                                     'facture': _facture_resume(facture)})
            facture = facturer_prestation(prestation, user=request.user)
            facture = _scope_factures(request.user).get(pk=facture.pk)
            return JsonResponse({'ok': True, 'message': 'Prestation facturée sur %s.' % (
                facture.reference or facture.id), 'facture': _facture_resume(facture)})
        if action == 'payer':
            facture = _scope_factures(request.user).filter(
                pk=request.POST.get('facture_id')).first()
            if facture is None:
                raise ValueError('Facture introuvable ou non autorisée.')
            paiement = enregistrer_paiement(
                facture,
                montant_usd=request.POST.get('montant_usd') or 0,
                montant_cdf=request.POST.get('montant_cdf') or 0,
                user=request.user,
                mode=(request.POST.get('mode') or 'ESPECES'),
                observation=request.POST.get('observation') or '',
                confirmer=(request.POST.get('confirmer') or '1') != '0')
            facture = _scope_factures(request.user).get(pk=facture.pk)
            return JsonResponse({
                'ok': True,
                'message': 'Paiement enregistré et confirmé.' if paiement.statut == 'CONFIRME'
                else 'Paiement enregistré, en attente de confirmation.',
                'facture': _facture_resume(facture),
                'paiement_id': paiement.id,
                'paiement_statut': paiement.statut,
            })
        if action == 'confirmer_paiement':
            paiement = Paiement.objects.filter(
                pk=request.POST.get('paiement_id'), statut='EN_ATTENTE').first()
            if paiement is None:
                raise ValueError('Paiement introuvable ou déjà traité.')
            facture_proprietaire = paiement.facture
            if not _scope_factures(request.user).filter(pk=facture_proprietaire.pk).exists():
                raise PermissionDenied('Paiement non autorisé.')
            valider_paiement(paiement, user=request.user)
            facture = _scope_factures(request.user).get(pk=facture_proprietaire.pk)
            return JsonResponse({'ok': True, 'message': 'Paiement confirmé.',
                                 'facture': _facture_resume(facture)})
        if action == 'forfaits_eligibles':
            prestation = _prestations_scope(request.user).filter(
                pk=request.POST.get('prestation_id')).first()
            if prestation is None:
                raise ValueError('Prestation introuvable ou non autorisée.')
            qs = (_prestations_scope(request.user)
                  .filter(source_type='SOIN', patient_id=prestation.patient_id,
                          facture__isnull=False)
                  .exclude(facture__statut='ANNULEE').exclude(pk=prestation.pk)
                  .exclude(statut='ANNULEE').distinct())
            return JsonResponse({'ok': True, 'forfaits': [
                {'id': f.id, 'designation': f.designation,
                 'facture_id': f.facture_id,
                 'facture': f.facture.reference if f.facture else '',
                 'montant_usd': float(f.montant_usd or 0),
                 'patient': f.patient.nom if f.patient else '—'}
                for f in qs.order_by('designation')[:100]]})
        if action == 'inclure_forfait':
            prestation = _prestations_scope(request.user).filter(
                pk=request.POST.get('prestation_id')).first()
            forfait = _prestations_scope(request.user).filter(
                pk=request.POST.get('forfait_id')).first()
            if prestation is None or forfait is None:
                raise ValueError('Consommation ou forfait introuvable ou non autorisé.')
            prestation = inclure_consommation_forfait(
                prestation, forfait, user=request.user)
            facture = _scope_factures(request.user).filter(pk=prestation.facture_id).first()
            return JsonResponse({'ok': True,
                                 'message': 'Consommation incluse dans le forfait %s.' % forfait.designation,
                                 'facture': _facture_resume(facture)})
        if action == 'facturer_consultation':
            consultation = Consultation.objects.filter(
                pk=request.POST.get('consultation_id')).first()
            if consultation is None:
                raise ValueError('Consultation introuvable.')
            if (getattr(request.user, 'surcu_id', None) and not request.user.is_superuser
                    and consultation.sirccussal_id not in (None, request.user.surcu_id)):
                raise PermissionDenied('Consultation hors de votre périmètre.')
            factures = facturer_consultation(consultation, user=request.user)
            if not factures:
                raise ValueError('Aucune facture ou prestation à facturer pour cette consultation.')
            premiere = _scope_factures(request.user).filter(pk=factures[0].pk).first()
            return JsonResponse({'ok': True,
                                 'message': 'Consultation traitée : %s facture(s).' % len(factures),
                                 'facture': _facture_resume(premiere)})
        if action == 'creer_prestations':
            ids = request.POST.getlist('prestation_ids')
            if not ids:
                raise ValueError('Sélectionnez au moins une prestation.')
            prestations = list(_prestations_scope(request.user).filter(
                pk__in=ids).exclude(statut='PAYEE').order_by('id'))
            if not prestations:
                raise ValueError('Aucune prestation sélectionnée exploitable.')
            from django.db import transaction as _transaction
            with _transaction.atomic():
                patients = {p.patient_id for p in prestations if p.patient_id}
                if len(patients) > 1:
                    raise ValueError('Les prestations sélectionnées doivent appartenir au même patient.')
                facture_cible = None
                factures = []
                for pr in prestations:
                    if pr.facture_id:
                        if facture_cible is None:
                            facture_cible = pr.facture
                        factures.append(pr.facture)
                        continue
                    facture = facturer_prestation(pr, user=request.user,
                                                  facture_cible=facture_cible)
                    if facture_cible is None:
                        facture_cible = facture
                    factures.append(facture)
                unique = {}
                for f in factures:
                    if f is not None:
                        unique[f.pk] = f
                premier = list(unique.values())[0] if unique else None
                if premier is None:
                    raise ValueError('Aucune facture créée.')
                premier = _scope_factures(request.user).get(pk=premier.pk)
                return JsonResponse({'ok': True, 'message': 'Facture %s — %s prestation(s).' % (
                    premier.reference or premier.id, len(prestations)),
                    'facture': _facture_resume(premier),
                    'factures': [_facture_resume(f) for f in
                                 [_scope_factures(request.user).get(pk=x) for x in unique]]})
        if action == 'valider_sans_encaisser':
            facture = None
            if request.POST.get('facture_id'):
                facture = _scope_factures(request.user).filter(
                    pk=request.POST.get('facture_id')).first()
            elif request.POST.get('prestation_id'):
                pr = _prestations_scope(request.user).filter(
                    pk=request.POST.get('prestation_id')).first()
                if pr is None:
                    raise ValueError('Prestation introuvable ou non autorisée.')
                facture = pr.facture or facturer_prestation(pr, user=request.user)
            elif request.POST.get('passage_id'):
                passage = _passages_scope(request.user).filter(
                    pk=request.POST.get('passage_id')).first()
                if passage is None:
                    raise ValueError('Venue introuvable ou non autorisée.')
                facture = creer_facture_venue(passage, user=request.user, etape='MANUEL')
            if facture is None:
                raise ValueError('Facture introuvable ou non autorisée.')
            if not _scope_factures(request.user).filter(pk=facture.pk).exists():
                raise PermissionDenied('Facture non autorisée.')
            facture = valider_sans_encaisser(
                facture, user=request.user,
                observation=(request.POST.get('observation') or ''))
            facture = _scope_factures(request.user).get(pk=facture.pk)
            return JsonResponse({'ok': True,
                                 'message': 'Facture validée sans encaissement.',
                                 'facture': _facture_resume(facture)})
        raise ValueError('Action inconnue.')
    except ValueError as exc:
        return JsonResponse({'ok': False, 'message': str(exc)})


@login_required
def facturation_page(request):
    if not _peut_facturer(request):
        raise PermissionDenied(
            "La facturation est réservée au poste FACTURATION.")
    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            if action == 'creer_facture':
                passage = Passage.objects.select_related(
                    'patient', 'service_soin', 'service_destination', 'motif').filter(
                        pk=request.POST.get('passage_id')).first()
                if passage is None:
                    raise ValueError('Venue introuvable.')
                facture = creer_facture_venue(passage, user=request.user, etape='MANUEL')
                if facture is None:
                    raise ValueError("Cette venue n'est pas facturable selon les règles de la société.")
                messages.success(request, 'Facture %s créée.' % (facture.reference or facture.id))
            elif action == 'payer':
                facture = Facture.objects.filter(pk=request.POST.get('facture_id')).first()
                if facture is None:
                    raise ValueError('Facture introuvable.')
                enregistrer_paiement(
                    facture,
                    montant_usd=request.POST.get('montant_usd') or 0,
                    montant_cdf=request.POST.get('montant_cdf') or 0,
                    user=request.user,
                    mode=(request.POST.get('mode') or 'ESPECES'),
                    observation=request.POST.get('observation') or '',
                    confirmer=(request.POST.get('confirmer') or '1') != '0')
                messages.success(request, 'Paiement enregistré.')
            elif action == 'prise_en_charge':
                facture = Facture.objects.filter(pk=request.POST.get('facture_id')).first()
                if facture is None:
                    raise ValueError('Facture introuvable.')
                ajouter_prise_en_charge(
                    facture,
                    request.POST.get('tiers') or '',
                    montant_usd=request.POST.get('couvert_usd') or 0,
                    montant_cdf=request.POST.get('couvert_cdf') or 0,
                    user=request.user,
                    observation=request.POST.get('observation') or '')
                messages.success(request, 'Prise en charge enregistrée.')
            elif action == 'facturer_prestation':
                prestation = PrestationFacturable.objects.filter(
                    pk=request.POST.get('prestation_id')).first()
                if prestation is None:
                    raise ValueError('Prestation introuvable.')
                facture = facturer_prestation(prestation, user=request.user)
                messages.success(request, 'Prestation facturée sur %s.' % (
                    facture.reference or facture.id))
            elif action == 'valider_paiement':
                paiement = Paiement.objects.filter(pk=request.POST.get('paiement_id')).first()
                if paiement is None:
                    raise ValueError('Paiement introuvable.')
                valider_paiement(paiement, user=request.user)
                messages.success(request, 'Paiement confirmé.')
            elif action == 'annuler_facture':
                facture = Facture.objects.filter(pk=request.POST.get('facture_id')).first()
                if facture is None:
                    raise ValueError('Facture introuvable.')
                annuler_facture(facture, user=request.user,
                                motif=request.POST.get('motif') or '')
                messages.success(request, 'Facture annulée.')
            elif action in ('regle_creer', 'regle_modifier', 'regle_toggle', 'regle_supprimer'):
                from django.utils.dateparse import parse_date
                def _regle_scope():
                    qs = RegleTarifaire.objects.all()
                    if getattr(request.user, 'surcu_id', None) and not request.user.is_superuser:
                        qs = qs.filter(sirccussal__in=succursales_accessibles(request.user))
                    return qs
                if action == 'regle_supprimer':
                    regle = _regle_scope().filter(pk=request.POST.get('regle_id')).first()
                    if regle is None:
                        raise ValueError('Règle introuvable ou non autorisée.')
                    if LigneFacture.objects.filter(regle=regle).exists():
                        raise ValueError('Cette règle est utilisée par des factures : désactivez-la au lieu de la supprimer.')
                    regle.delete(); messages.success(request, 'Règle tarifaire supprimée.')
                elif action == 'regle_toggle':
                    regle = _regle_scope().filter(pk=request.POST.get('regle_id')).first()
                    if regle is None:
                        raise ValueError('Règle introuvable ou non autorisée.')
                    regle.actif = not regle.actif; regle.user = request.user; regle.save()
                    messages.success(request, 'Règle tarifaire %s.' % ('réactivée' if regle.actif else 'désactivée'))
                else:
                    if action == 'regle_modifier':
                        regle = _regle_scope().filter(pk=request.POST.get('regle_id')).first()
                        if regle is None:
                            raise ValueError('Règle introuvable ou non autorisée.')
                    else:
                        regle = RegleTarifaire(user=request.user, sirccussal=request.user.surcu)
                    service = ServiceSoin.objects.filter(pk=request.POST.get('service') or None).first()
                    motif = MotifPassage.objects.filter(pk=request.POST.get('motif') or None).first()
                    tt = TypeTraitement.objects.filter(
                        pk=request.POST.get('type_traitement') or None).first()
                    regle.service = service; regle.motif = motif
                    regle.type_traitement = tt
                    regle.type_regle = (request.POST.get('type_regle') or 'FACTURABLE')
                    regle.montant_usd = float((request.POST.get('montant_usd') or '0').replace(',', '.') or 0)
                    regle.montant_cdf = float((request.POST.get('montant_cdf') or '0').replace(',', '.') or 0)
                    regle.devise = (request.POST.get('devise') or 'USD')
                    regle.libelle = (request.POST.get('libelle') or '').strip()[:150] or None
                    regle.date_debut = parse_date(request.POST.get('date_debut') or '')
                    regle.date_fin = parse_date(request.POST.get('date_fin') or '')
                    regle.actif = request.POST.get('actif') == 'on'
                    regle.user = request.user
                    regle.save()
                    messages.success(request, 'Règle tarifaire enregistrée.')
            elif action == 'orienter':
                passage = Passage.objects.filter(pk=request.POST.get('passage_id')).first()
                service = ServiceSoin.objects.filter(pk=request.POST.get('service_id')).first()
                if passage is None or service is None:
                    raise ValueError('Venue ou service introuvable.')
                facture = passage.factures.exclude(statut='ANNULEE').order_by('-id').first()
                if facture is not None and facture.statut not in ('PAYEE', 'AUTORISEE'):
                    raise ValueError("La facture n'est pas soldée ou autorisée.")
                orienter_passage(passage, service, user=request.user)
                messages.success(request, 'Patient orienté vers %s.' % service.designation)
        except ValueError as exc:
            messages.error(request, str(exc))
        cible = (request.POST.get('retour') or
                 ('creer' if action in ('creer_facture', 'payer', 'prise_en_charge',
                                         'facturer_prestation', 'valider_paiement',
                                         'annuler_facture') else 'regles'))
        return redirect(reverse('centremedical:facturation') + '?onglet=' + cible)

    toutes_factures = _scope_factures(request.user)
    factures_payees = (toutes_factures.filter(statut='PAYEE', reste_usd__lte=0.001,
                                               reste_cdf__lte=0.001)
                       .order_by('-updated_at', '-created_at'))
    factures_a_traiter = (toutes_factures.exclude(statut='ANNULEE')
                          .exclude(statut='PAYEE').order_by('-created_at', '-id'))
    factures = toutes_factures.order_by('-created_at', '-id')[:500]
    paiements_attente = (Paiement.objects.filter(statut='EN_ATTENTE')
                         .select_related('facture', 'facture__patient', 'caissier')
                         .order_by('-date_paiement'))
    if getattr(request.user, 'surcu_id', None) and not request.user.is_superuser:
        paiements_attente = paiements_attente.filter(
            Q(facture__sirccussal__in=succursales_accessibles(request.user))
            | Q(facture__sirccussal__isnull=True))
    passages = (Passage.objects.select_related('patient', 'service_soin',
                                              'service_destination', 'motif')
                .filter(patient__isnull=False))
    if getattr(request.user, 'surcu_id', None) and not request.user.is_superuser:
        passages = passages.filter(
            Q(sirccussal__in=succursales_accessibles(request.user))
            | Q(sirccussal__isnull=True))
    passages_base = passages.order_by('-id')
    passages = passages_base[:200]
    regles_qs = RegleTarifaire.objects.select_related('service', 'motif', 'sirccussal')
    if getattr(request.user, 'surcu_id', None) and not request.user.is_superuser:
        regles_qs = regles_qs.filter(
            Q(sirccussal__in=succursales_accessibles(request.user))
            | Q(sirccussal__isnull=True))
    regles = regles_qs.order_by('service__designation', 'motif__designation', 'id')[:200]
    regle_edition = None
    if request.GET.get('regle'):
        regle_edition = regles_qs.filter(pk=request.GET.get('regle')).first()
    prestations = (PrestationFacturable.objects.select_related(
        'patient', 'passage', 'consultation', 'prescripteur',
        'service_origine', 'service_destination', 'examen_effectue',
        'facture').exclude(statut='ANNULEE')
        .exclude(source_type='CONSOMMATION', patient__isnull=True,
                 consultation__isnull=True))
    if getattr(request.user, 'surcu_id', None) and not request.user.is_superuser:
        prestations = prestations.filter(
            Q(sirccussal__in=succursales_accessibles(request.user))
            | Q(sirccussal__isnull=True))
    # Prestations à traiter : non facturées OU rattachées à une facture non
    # soldée ; les prestations déjà payées/annulées quittent la file.
    prestations = (prestations.exclude(statut='PAYEE')
                   .filter(Q(facture__isnull=True)
                           | ~Q(facture__statut__in=('PAYEE', 'ANNULEE')))
                   .prefetch_related('facture__paiements')
                   .order_by('-date_prestation', '-id')[:500])
    prestations = list(prestations)
    for pr in prestations:
        pr.paiement_attente = None
        if pr.facture_id:
            pr.paiement_attente = next(
                (x for x in pr.facture.paiements.all() if x.statut == 'EN_ATTENTE'),
                None)
    passages_attente = list(
        passages_base.filter(statut_venue__in=('ARRIVEE', 'EN_ATTENTE_CAISSE'))
        .prefetch_related('factures__paiements')[:200])
    for p in passages_attente:
        p.facture_courante = next(
            (f for f in p.factures.all() if f.statut != 'ANNULEE'), None)
        p.paiement_attente = next(
            (x for x in p.facture_courante.paiements.all()
             if x.statut == 'EN_ATTENTE'), None) if p.facture_courante else None
    passages_a_orienter = passages_base.filter(statut_venue='A_ORIENTER')[:100]
    services = ServiceSoin.objects.filter(actif=True).order_by('designation')
    motifs = MotifPassage.objects.filter(actif=True).order_by('designation')
    type_traitements = TypeTraitement.objects.filter(actif=True).order_by('ordre', 'designation')
    from .models import ParametreFacturationSociete
    parametres = ParametreFacturationSociete.objects.select_related(
        'societe', 'etablissement').prefetch_related(
        'services_factures', 'services_exoneres')[:50]
    # Statistiques financières du poste (jamais celles de la réception).
    from django.utils import timezone as _tz
    from datetime import timedelta as _td
    today = _tz.localdate()
    debut_mois = today.replace(day=1)
    scope_simple = _scope_factures(request.user)
    def _solde_sum(qs):
        usd = cdf = 0.0
        for ligne in qs.values('id', 'reste_usd', 'reste_cdf'):
            usd += float(ligne['reste_usd'] or 0)
            cdf += float(ligne['reste_cdf'] or 0)
        return round(usd, 2), round(cdf, 2)
    def _enc_sum(qs):
        agg = qs.aggregate(usd=Sum('montant_usd'), cdf=Sum('montant_cdf'))
        return round(float(agg['usd'] or 0), 2), round(float(agg['cdf'] or 0), 2)
    paiements_confirmes = Paiement.objects.filter(
        statut='CONFIREE' if False else 'CONFIRME', facture__in=scope_simple)
    def _payees_count(debut, fin):
        return (scope_simple.filter(statut='PAYEE', reste_usd__lte=0.001,
                                    reste_cdf__lte=0.001,
                                    paiements__statut='CONFIRME',
                                    paiements__date_confirmation__date__gte=debut,
                                    paiements__date_confirmation__date__lte=fin)
                .distinct().count())
    solde_jour_usd, solde_jour_cdf = _solde_sum(
        scope_simple.exclude(statut__in=('ANNULEE', 'PAYEE'))
        .filter(created_at__date=today))
    solde_mois_usd, solde_mois_cdf = _solde_sum(
        scope_simple.exclude(statut__in=('ANNULEE', 'PAYEE'))
        .filter(created_at__date__gte=debut_mois, created_at__date__lte=today))
    enc_jour = _enc_sum(paiements_confirmes.filter(date_confirmation__date=today))
    enc_mois = _enc_sum(paiements_confirmes.filter(
        date_confirmation__date__gte=debut_mois,
        date_confirmation__date__lte=today))
    stats_finance = {
        'factures_a_traiter': factures_a_traiter.count(),
        'en_attente': factures_a_traiter.filter(statut='EN_ATTENTE_CAISSE').count(),
        'partielles': factures_a_traiter.filter(statut='PARTIELLEMENT_PAYEE').count(),
        'payees': factures_payees.count(),
        'encaisse_usd': _enc_sum(paiements_confirmes)[0],
        'encaisse_cdf': _enc_sum(paiements_confirmes)[1],
        'solde_usd': _solde_sum(scope_simple.exclude(statut__in=('ANNULEE', 'PAYEE')))[0],
        'solde_cdf': _solde_sum(scope_simple.exclude(statut__in=('ANNULEE', 'PAYEE')))[1],
        'prestations_attente': len([p for p in prestations if not p.facture_id]),
        'partielles': factures_a_traiter.filter(statut='PARTIELLEMENT_PAYEE').count(),
        'jour': {
            'a_traiter': factures_a_traiter.filter(created_at__date=today).count(),
            'reglees': _payees_count(today, today),
            'encaisse_usd': enc_jour[0], 'encaisse_cdf': enc_jour[1],
            'solde_usd': solde_jour_usd, 'solde_cdf': solde_jour_cdf,
        },
        'mois': {
            'a_traiter': factures_a_traiter.filter(
                created_at__date__gte=debut_mois,
                created_at__date__lte=today).count(),
            'reglees': _payees_count(debut_mois, today),
            'encaisse_usd': enc_mois[0], 'encaisse_cdf': enc_mois[1],
            'solde_usd': solde_mois_usd, 'solde_cdf': solde_mois_cdf,
        },
    }
    onglet = (request.GET.get('onglet') or 'tableau').strip()
    if onglet not in ('tableau', 'creer', 'prestations', 'factures', 'regles', 'facturation'):
        onglet = 'tableau'
    if onglet == 'facturation':
        onglet = 'factures'
    periode, date_debut, date_fin, periode_libelle = _periode_rapport(request)
    return render(request, 'facturation.html', {
        'onglet': onglet,
        'periode': periode,
        'date_debut': date_debut,
        'date_fin': date_fin,
        'periode_libelle': periode_libelle,
        'parametres': parametres,
        'factures': factures,
        'factures_a_traiter': factures_a_traiter,
        'factures_payees': factures_payees,
        'stats_finance': stats_finance,
        'paiements_attente': paiements_attente,
        'passages': passages,
        'passages_attente': passages_attente,
        'passages_a_orienter': passages_a_orienter,
        'services': services,
        'motifs': motifs,
        'type_traitements': type_traitements,
        'prestations': prestations,
        'prestations_examens': [p for p in prestations if p.source_type == 'EXAMEN'],
        'prestations_soins': [p for p in prestations if p.source_type == 'SOIN'],
        'prestations_pharmacie': [p for p in prestations if p.source_type == 'PHARMACIE'],
        'prestations_actes': [p for p in prestations if p.source_type in ('ACTE', 'CONSOMMATION')],
        'prestations_venues': [p for p in prestations if p.source_type == 'VENUE'],
        'regles': regles,
        'regle_edition': regle_edition,
        'regle_types': TYPES_REGLE_TARIFAIRE,
        'prises': PriseEnCharge.objects.select_related('facture', 'patient').order_by('-id')[:100],
    })


@login_required
def facture_recu(request, facture_id):
    if not _peut_facturer(request):
        raise PermissionDenied("Reçu réservé au poste FACTURATION.")
    facture = get_object_or_404(Facture.objects.select_related(
        'patient', 'passage', 'service', 'motif'), pk=facture_id)
    return render(request, 'facture_recu.html', {'facture': facture,
                                                 'paiements': facture.paiements.all()})

@login_required
def facture_corriger(request, facture_id):
    if not _peut_facturer(request):
        raise PermissionDenied("Correction réservée au poste FACTURATION.")
    facture = _scope_factures(request.user).filter(pk=facture_id).first()
    if facture is None:
        return HttpResponse('Facture introuvable.', status=404)
    if request.method == 'POST':
        designations = request.POST.getlist('designation[]')
        quantites = request.POST.getlist('quantite[]')
        usds = request.POST.getlist('montant_usd[]')
        cdfs = request.POST.getlist('montant_cdf[]')
        types = request.POST.getlist('type_regle[]')
        lignes = []
        for i, designation in enumerate(designations):
            if not (designation or '').strip():
                continue
            lignes.append({
                'designation': designation,
                'quantite': quantites[i] if i < len(quantites) else 1,
                'montant_usd': usds[i] if i < len(usds) else 0,
                'montant_cdf': cdfs[i] if i < len(cdfs) else 0,
                'type_regle': types[i] if i < len(types) else 'FACTURABLE',
            })
        try:
            corriger_facture(facture, lignes, user=request.user,
                             motif=request.POST.get('motif') or '')
            messages.success(request, 'Facture corrigée.')
            return redirect('centremedical:facture_recu', facture_id=facture.id)
        except ValueError as exc:
            messages.error(request, str(exc))
    return render(request, 'facture_corriger.html', {'facture': facture,
                                                     'lignes': facture.lignes.all()})


@login_required
def facture_recu_pdf(request, facture_id):
    if not _peut_facturer(request):
        raise PermissionDenied("PDF réservé au poste FACTURATION.")
    facture = _scope_factures(request.user).filter(pk=facture_id).first()
    if facture is None:
        return HttpResponse('Facture introuvable.', status=404)
    from io import BytesIO
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table
    from django.utils.html import escape
    from django.utils import timezone as _tz
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=1.4*cm,
                            rightMargin=1.4*cm, topMargin=1.5*cm,
                            bottomMargin=1.5*cm, title='Reçu facture')
    styles = getSampleStyleSheet()
    small = ParagraphStyle('small', parent=styles['Normal'], fontSize=8)
    h = ParagraphStyle('h', parent=styles['Heading2'], fontSize=14)
    story = [Paragraph('REÇU DE PAIEMENT — MEDIFLOW', h), Spacer(1, 8),
             Paragraph('Facture : <b>%s</b><br/>Patient : <b>%s</b><br/>Date : %s<br/>Statut : %s' % (
                 escape(str(facture.reference or facture.id)),
                 escape(str(facture.patient.nom if facture.patient else '—')),
                 _tz.localtime().strftime('%d/%m/%Y %H:%M'),
                 escape(facture.get_statut_display())), styles['Normal']), Spacer(1, 12)]
    rows = [['Prestation', 'Qté', 'USD', 'CDF', 'Règle']]
    for l in facture.lignes.all():
        rows.append([l.designation, str(l.quantite), '%.2f' % l.montant_usd,
                     '%.2f' % l.montant_cdf, l.get_type_regle_display()])
    rows.append(['TOTAL', '', '%.2f' % facture.total_usd,
                 '%.2f' % facture.total_cdf, ''])
    rows.append(['RESTE DÛ', '', '%.2f' % facture.reste_usd,
                 '%.2f' % facture.reste_cdf, ''])
    table = Table(rows, colWidths=[6*cm, 1.5*cm, 2.5*cm, 2.5*cm, 3*cm])
    table.setStyle([('GRID', (0,0), (-1,-1), .4, '#9AA5B1'),
                    ('BACKGROUND', (0,0), (-1,0), '#E6E9FA'),
                    ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
                    ('FONTSIZE', (0,0), (-1,-1), 8),
                    ('VALIGN', (0,0), (-1,-1), 'TOP')])
    story += [table, Spacer(1, 10), Paragraph('Paiements', styles['Heading4'])]
    prows = [['Date', 'Mode', 'Statut', 'USD', 'CDF']]
    for p in facture.paiements.all():
        prows.append([_tz.localtime(p.date_paiement).strftime('%d/%m/%Y %H:%M'),
                      p.get_mode_display(), p.get_statut_display(),
                      '%.2f' % p.montant_usd, '%.2f' % p.montant_cdf])
    pt = Table(prows, colWidths=[4*cm, 3.5*cm, 3.5*cm, 2.5*cm, 2.5*cm])
    pt.setStyle([('GRID', (0,0), (-1,-1), .4, '#9AA5B1'),
                 ('FONTSIZE', (0,0), (-1,-1), 8)])
    story.append(pt)
    doc.build(story)
    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = 'inline; filename="recu_facture_%s.pdf"' % facture.id
    return response


# ---------------------------------------------------------------------------
# Rapports PDF par carte du tableau de bord de facturation (sans capture UI)
# ---------------------------------------------------------------------------
def _periode_rapport(request):
    from datetime import date, datetime
    from django.utils import timezone
    today = timezone.localdate()
    periode = (request.GET.get('periode') or 'mois').strip()
    debut = today
    fin = today
    libelle = "Aujourd'hui"
    if periode == 'mois':
        debut = today.replace(day=1)
        fin = today
        libelle = 'Mois en cours'
    elif periode == 'personnalise':
        try:
            debut = datetime.strptime(request.GET.get('date_debut') or '', '%Y-%m-%d').date()
        except ValueError:
            debut = today
        try:
            fin = datetime.strptime(request.GET.get('date_fin') or '', '%Y-%m-%d').date()
        except ValueError:
            fin = today
        if debut > fin:
            debut, fin = fin, debut
        libelle = 'Période personnalisée'
    else:
        periode = 'jour'
    return periode, debut, fin, libelle


def _donnees_carte(user, code, debut, fin):
    from django.utils import timezone
    from datetime import datetime as _dt
    base_f = _scope_factures(user)
    rows = []
    summary = []
    titre = ''
    columns = []
    if code == 'a_traiter':
        titre = 'Factures à traiter'
        qs = (base_f.exclude(statut__in=('ANNULEE', 'PAYEE'))
              .filter(created_at__date__gte=debut, created_at__date__lte=fin)
              .order_by('created_at', 'id'))
        columns = ['N° facture', 'Date création', 'Patient', 'Venue / consultation',
                   'Service', 'Total USD', 'Total CDF', 'Payé USD', 'Solde USD', 'Statut']
        total_usd = total_cdf = solde_usd = solde_cdf = 0.0
        for f in qs:
            total_usd += float(f.total_usd or 0); total_cdf += float(f.total_cdf or 0)
            solde_usd += float(f.reste_usd or 0); solde_cdf += float(f.reste_cdf or 0)
            passage = f.passage
            venue = (getattr(passage, 'numero_venue', None) or f.passage_id
                     or (('Consultation #%s' % f.consultation_id) if f.consultation_id else '—'))
            service = (getattr(passage, 'service_soin', None) or f.service)
            rows.append([f.reference or ('FACT-%s' % f.id),
                         f.created_at.strftime('%d/%m/%Y %H:%M') if f.created_at else '—',
                         f.patient.nom if f.patient else '—', str(venue),
                         service.designation if service else '—',
                         '%.2f' % float(f.total_usd or 0), '%.2f' % float(f.total_cdf or 0),
                         '%.2f' % float(f.paye_usd or 0), '%.2f' % float(f.reste_usd or 0),
                         f.get_statut_display()])
        summary = [('Nombre de factures à traiter', qs.count()),
                   ('Total facturé USD', '%.2f' % total_usd),
                   ('Total facturé CDF', '%.2f' % total_cdf),
                   ('Solde restant USD', '%.2f' % solde_usd),
                   ('Solde restant CDF', '%.2f' % solde_cdf)]
    elif code == 'reglees':
        titre = 'Factures réglées'
        qs = (base_f.filter(statut='PAYEE', reste_usd__lte=0.001, reste_cdf__lte=0.001,
                            paiements__statut='CONFIRME',
                            paiements__date_confirmation__date__gte=debut,
                            paiements__date_confirmation__date__lte=fin)
              .distinct().order_by('-updated_at', 'id'))
        columns = ['N° facture', 'Date règlement', 'Patient', 'Venue / consultation',
                   'Total USD', 'Total CDF', 'Payé USD', 'Mode', 'Agent']
        total_usd = total_cdf = 0.0
        for f in qs:
            total_usd += float(f.total_usd or 0); total_cdf += float(f.total_cdf or 0)
            p = next((x for x in f.paiements.all() if x.statut == 'CONFIRME'), None)
            passage = f.passage
            venue = (getattr(passage, 'numero_venue', None) or f.passage_id
                     or (('Consultation #%s' % f.consultation_id) if f.consultation_id else '—'))
            rows.append([f.reference or ('FACT-%s' % f.id),
                         (p.date_confirmation or p.date_paiement).strftime('%d/%m/%Y %H:%M')
                         if p and (p.date_confirmation or p.date_paiement) else '—',
                         f.patient.nom if f.patient else '—', str(venue),
                         '%.2f' % float(f.total_usd or 0), '%.2f' % float(f.total_cdf or 0),
                         '%.2f' % float(f.paye_usd or 0),
                         p.get_mode_display() if p else '—',
                         (p.confirme_par.get_full_name() or p.confirme_par.username)
                         if p and p.confirme_par else (p.caissier.username if p and p.caissier else '—')])
        summary = [('Nombre de factures réglées', qs.count()),
                   ('Total réglé USD', '%.2f' % total_usd),
                   ('Total réglé CDF', '%.2f' % total_cdf)]
    elif code == 'encaissees':
        titre = 'Encaissements confirmés'
        scope = base_f
        qs = (Paiement.objects.filter(statut='CONFIRME', facture__in=scope,
                                      date_confirmation__date__gte=debut,
                                      date_confirmation__date__lte=fin)
              .select_related('facture', 'facture__patient', 'facture__passage',
                              'confirme_par', 'caissier').order_by('-date_confirmation', '-id'))
        columns = ['Date confirmation', 'N° facture', 'Patient', 'Venue',
                   'Mode', 'Montant USD', 'Montant CDF', 'Agent']
        tot_usd = tot_cdf = 0.0
        for p in qs:
            tot_usd += float(p.montant_usd or 0); tot_cdf += float(p.montant_cdf or 0)
            passage = p.facture.passage if p.facture else None
            venue = (getattr(passage, 'numero_venue', None) or (p.facture.passage_id if p.facture else '—') or '—')
            agent = p.confirme_par or p.caissier
            rows.append([p.date_confirmation.strftime('%d/%m/%Y %H:%M') if p.date_confirmation else '—',
                         p.facture.reference if p.facture else '—',
                         p.facture.patient.nom if p.facture and p.facture.patient else '—',
                         str(venue), p.get_mode_display(),
                         '%.2f' % float(p.montant_usd or 0),
                         '%.2f' % float(p.montant_cdf or 0),
                         (agent.get_full_name() or agent.username) if agent else '—'])
        summary = [('Nombre de paiements confirmés', qs.count()),
                   ('Total encaissé USD', '%.2f' % tot_usd),
                   ('Total encaissé CDF', '%.2f' % tot_cdf)]
    elif code == 'soldes':
        titre = 'Soldes restant à payer'
        qs = (base_f.exclude(statut__in=('ANNULEE', 'PAYEE'))
              .filter(created_at__date__gte=debut, created_at__date__lte=fin)
              .order_by('created_at', 'id'))
        columns = ['N° facture', 'Date création', 'Patient', 'Venue',
                   'Total USD', 'Payé USD', 'Solde USD', 'Solde CDF', 'Statut']
        solde_usd = solde_cdf = 0.0
        for f in qs:
            solde_usd += float(f.reste_usd or 0); solde_cdf += float(f.reste_cdf or 0)
            passage = f.passage
            venue = (getattr(passage, 'numero_venue', None) or f.passage_id or '—')
            rows.append([f.reference or ('FACT-%s' % f.id),
                         f.created_at.strftime('%d/%m/%Y %H:%M') if f.created_at else '—',
                         f.patient.nom if f.patient else '—', str(venue),
                         '%.2f' % float(f.total_usd or 0),
                         '%.2f' % float(f.paye_usd or 0),
                         '%.2f' % float(f.reste_usd or 0),
                         '%.2f' % float(f.reste_cdf or 0),
                         f.get_statut_display()])
        summary = [('Nombre de factures avec solde', qs.count()),
                   ('Solde restant USD', '%.2f' % solde_usd),
                   ('Solde restant CDF', '%.2f' % solde_cdf)]
    elif code == 'prestations':
        titre = 'Prestations en attente de facturation'
        qs = (_prestations_scope(user).filter(facture__isnull=True,
                                              date_prestation__date__gte=debut,
                                              date_prestation__date__lte=fin)
              .order_by('-date_prestation', '-id'))
        columns = ['Date', 'Type', 'Prestation', 'Patient', 'Venue', 'Quantité',
                   'Prix unit. USD', 'Montant USD', 'Montant CDF', 'Statut']
        total_usd = total_cdf = 0.0
        for pr in qs:
            total_usd += float(pr.montant_usd or 0); total_cdf += float(pr.montant_cdf or 0)
            rows.append([pr.date_prestation.strftime('%d/%m/%Y %H:%M') if pr.date_prestation else '—',
                         pr.get_source_type_display(), pr.designation,
                         pr.patient.nom if pr.patient else '—',
                         (getattr(pr.passage, 'numero_venue', None) or pr.passage_id or '—'),
                         pr.quantite, '%.2f' % float(pr.prix_unitaire_usd or 0),
                         '%.2f' % float(pr.montant_usd or 0),
                         '%.2f' % float(pr.montant_cdf or 0), pr.get_statut_display()])
        summary = [('Nombre de prestations en attente', qs.count()),
                   ('Montant total USD', '%.2f' % total_usd),
                   ('Montant total CDF', '%.2f' % total_cdf)]
    elif code == 'partielles':
        titre = 'Factures partiellement réglées'
        qs = (base_f.filter(statut='PARTIELLEMENT_PAYEE',
                            created_at__date__gte=debut,
                            created_at__date__lte=fin).order_by('created_at', 'id'))
        columns = ['N° facture', 'Date création', 'Patient', 'Venue',
                   'Total USD', 'Payé USD', 'Solde USD', 'Solde CDF', 'Statut']
        solde_usd = solde_cdf = 0.0
        for f in qs:
            solde_usd += float(f.reste_usd or 0); solde_cdf += float(f.reste_cdf or 0)
            passage = f.passage
            venue = (getattr(passage, 'numero_venue', None) or f.passage_id or '—')
            rows.append([f.reference or ('FACT-%s' % f.id),
                         f.created_at.strftime('%d/%m/%Y %H:%M') if f.created_at else '—',
                         f.patient.nom if f.patient else '—', str(venue),
                         '%.2f' % float(f.total_usd or 0),
                         '%.2f' % float(f.paye_usd or 0),
                         '%.2f' % float(f.reste_usd or 0),
                         '%.2f' % float(f.reste_cdf or 0),
                         f.get_statut_display()])
        summary = [('Nombre de factures partiellement réglées', qs.count()),
                   ('Solde restant USD', '%.2f' % solde_usd),
                   ('Solde restant CDF', '%.2f' % solde_cdf)]
    else:
        raise ValueError('Carte inconnue.')
    return {'code': code, 'titre': titre, 'columns': columns, 'rows': rows,
            'summary': summary, 'debut': debut, 'fin': fin}


@login_required
def facturation_carte_pdf(request, code):
    if not _peut_facturer(request):
        return HttpResponse('Accès refusé.', status=403, content_type='text/plain; charset=utf-8')
    try:
        periode, debut, fin, libelle = _periode_rapport(request)
        data = _donnees_carte(request.user, code, debut, fin)
    except ValueError as exc:
        return HttpResponse(str(exc), status=404, content_type='text/plain; charset=utf-8')
    from io import BytesIO
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from django.utils.html import escape
    from django.utils import timezone
    from .rapport_theme import (dessiner_entete_et_pied, marge_haute,
                                styles_de_base)
    from .report_logo import logo_de
    buffer = BytesIO()
    base = styles_de_base()
    title = ParagraphStyle('CarteTitre', parent=base['TitreDocument'], fontSize=13, leading=16, alignment=1)
    meta = ParagraphStyle('CarteMeta', parent=base['Normal'], fontName='Helvetica', fontSize=8, leading=11)
    petit = ParagraphStyle('CartePetit', parent=base['Normal'], fontName='Helvetica', fontSize=7, leading=9)
    petit_b = ParagraphStyle('CartePetitB', parent=petit, fontName='Helvetica-Bold')
    paysage = len(data['columns']) >= 7
    pagesize = landscape(A4) if paysage else A4
    largeur = pagesize[0] - 2.2 * cm
    succ = getattr(request.user, 'surcu', None)
    societe = getattr(succ, 'societe', None)
    story = [
        Paragraph('FACTURATION — %s' % data['titre'].upper(), title), Spacer(1, 5),
        Paragraph('Période : <b>%s</b> — du %s au %s' % (
            escape(libelle), debut.strftime('%d/%m/%Y'), fin.strftime('%d/%m/%Y')), meta),
        Spacer(1, 5),
        Paragraph('Société : <b>%s</b> — Succursale : <b>%s</b> — Généré le %s par <b>%s</b>' % (
            escape(str(getattr(societe, 'libelle', '') or '—')),
            escape(str(getattr(succ, 'designation', '') or '—')),
            timezone.localtime().strftime('%d/%m/%Y %H:%M'),
            escape(request.user.get_full_name() or request.user.username)), meta),
        Spacer(1, 9),
    ]
    if data['summary']:
        rows = [[Paragraph(escape(str(k)), petit_b), Paragraph(escape(str(v)), petit)]
                for k, v in data['summary']]
        t = Table(rows, colWidths=[largeur * .55, largeur * .45])
        t.setStyle([('GRID', (0, 0), (-1, -1), .35, colors.HexColor('#9AA5B1')),
                    ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#F2F4FA')),
                    ('TOPPADDING', (0, 0), (-1, -1), 3),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 3)])
        story += [t, Spacer(1, 9)]
    if data['columns']:
        head = [Paragraph(escape(c), petit_b) for c in data['columns']]
        table_rows = [head]
        for row in data['rows']:
            table_rows.append([Paragraph(escape(str(v if v is not None else '—')), petit)
                               for v in row])
        if not data['rows']:
            table_rows.append([Paragraph('Aucune donnée pour cette période.', petit)]
                              + [''] * (len(data['columns']) - 1))
        weights = [1.4, 1.1, 1.5, 1.3, 1.5, 1.0, 1.0, 1.0, 1.0, 1.0][:len(data['columns'])]
        total_w = sum(weights) or 1
        widths = [largeur * w / total_w for w in weights]
        t = Table(table_rows, colWidths=widths, repeatRows=1)
        t.setStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#DDE3EA')),
                    ('GRID', (0, 0), (-1, -1), .3, colors.HexColor('#9AA5B1')),
                    ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                    ('TOPPADDING', (0, 0), (-1, -1), 2),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 2)])
        story.append(t)
    doc = SimpleDocTemplate(buffer, pagesize=pagesize,
                            leftMargin=1.1 * cm, rightMargin=1.1 * cm,
                            topMargin=marge_haute(), bottomMargin=3.4 * cm,
                            title=data['titre'],
                            author=request.user.get_full_name() or request.user.username)
    def entete(canvas, document):
        dessiner_entete_et_pied(canvas, document, succ, logo=logo_de(succ),
                                mention='Rapport de facturation — %s' % data['titre'])
    doc.build(story, onFirstPage=entete, onLaterPages=entete)
    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = 'inline; filename="facturation_%s_%s.pdf"' % (
        code, debut.strftime('%Y%m%d'))
    return response


@login_required
def facture_thermique(request, facture_id):
    if not _peut_facturer(request):
        raise PermissionDenied("Reçu réservé au poste FACTURATION.")
    facture = _scope_factures(request.user).filter(pk=facture_id).first()
    if facture is None:
        return HttpResponse('Facture introuvable.', status=404)
    paiements = facture.paiements.all().order_by('-id')
    lignes = facture.lignes.all().order_by('id')
    confirmes = list(paiements.filter(statut='CONFIRME'))
    succ = getattr(request.user, 'surcu', None)
    societe = getattr(succ, 'societe', None)
    return render(request, 'facture_thermique.html', {
        'facture': facture, 'lignes': lignes, 'paiements': paiements,
        'succursale': succ, 'societe': societe,
        'dernier_paiement': confirmes[0] if confirmes else None,
        'paye_usd': sum(float(x.montant_usd or 0) for x in confirmes),
        'paye_cdf': sum(float(x.montant_cdf or 0) for x in confirmes),
        'prise_en_charge': facture.prises_en_charge.order_by('-id').first() if hasattr(facture, 'prises_en_charge') else facture.priseencharge_set.order_by('-id').first(),
    })


@login_required
def facture_consultation_recap(request, consultation_id):
    if not _peut_facturer(request):
        raise PermissionDenied("Récapitulatif réservé au poste FACTURATION.")
    consultation = Consultation.objects.select_related(
        'patient', 'service_soin', 'medecin').filter(pk=consultation_id).first()
    if consultation is None:
        return HttpResponse('Consultation introuvable.', status=404)
    if (getattr(request.user, 'surcu_id', None) and not request.user.is_superuser
            and consultation.sirccussal_id not in (None, request.user.surcu_id)):
        raise PermissionDenied('Consultation hors de votre périmètre.')
    recap = resume_consultation(consultation)
    succ = getattr(request.user, 'surcu', None)
    modele = ('facture_consultation_recap_80.html'
              if str(request.GET.get('format') or '') == '80'
              else 'facture_consultation_recap.html')
    return render(request, modele, {
        'consultation': consultation, 'recap': recap,
        'succursale': succ, 'societe': getattr(succ, 'societe', None),
    })


@login_required
def paiement_recu(request, paiement_id):
    """Reçu individuel d'un encaissement, sans les autres paiements."""
    if not _peut_facturer(request):
        raise PermissionDenied("Reçu réservé au poste FACTURATION.")
    paiement = (Paiement.objects.select_related(
        'facture', 'facture__patient', 'facture__passage', 'facture__service',
        'caissier', 'confirme_par', 'caisse')
        .filter(pk=paiement_id).first())
    if paiement is None:
        return HttpResponse('Paiement introuvable.', status=404)
    if not _scope_factures(request.user).filter(pk=paiement.facture_id).exists():
        raise PermissionDenied('Paiement hors de votre périmètre.')
    succ = getattr(request.user, 'surcu', None)
    societe = getattr(succ, 'societe', None)
    return render(request, 'paiement_recu.html', {
        'paiement': paiement, 'facture': paiement.facture,
        'succursale': succ, 'societe': societe,
    })
