# -*- coding: utf-8 -*-
"""
Traitements infirmiers ambulatoires (affectés à une infirmière).

- TraitementInfirmier : soin/traitement affecté à une infirmière (créé
  automatiquement quand une consultation est affectée à une infirmière).
- ObservationInfirmiere : ce que l'infirmière a réellement effectué.

Sécurité BACKEND : une infirmière VOIT les traitements / observations du
service, mais ne peut enregistrer un soin que sur ses propres affectations.
"""
from django.db import transaction
from django.db.models import Q
from django.shortcuts import render
from django.urls import reverse
from django.http import JsonResponse
from django.utils import timezone
from django.contrib.auth.decorators import login_required
from datetime import datetime

from parametrage.models import succursales_accessibles

from .models import (TraitementInfirmier, ObservationInfirmiere, ObservationActe,
                     ActeMedical, Medecin)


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
    from .models import TypeTraitement
    types_qs = TypeTraitement.objects.filter(actif=True)
    if getattr(request.user, 'surcu_id', None) and not request.user.is_superuser:
        types_qs = types_qs.filter(Q(sirccussal__in=succursales_accessibles(request.user))
                                   | Q(sirccussal__isnull=True))
    return render(request, 'traitements_infirmiers.html', {
        'liste_traitements': traitements,
        'liste_observations': observations,
        'types_traitement': types_qs.order_by('ordre', 'designation'),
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
                'actes': [
                    {'id': oa.acte_id, 'code': oa.acte.code, 'libelle': oa.acte.libelle}
                    for oa in o.actes_realises.select_related('acte') if oa.statut == 'REALISE'
                ],
            }
            for o in t.observations.select_related('infirmiere').order_by('-date_soin')
        ]

        prescriptions_medicales = []
        if t.consultation_id:
            from .models import PrescriptionMedicale
            for presc in (PrescriptionMedicale.objects
                          .filter(consultation_id=t.consultation_id)
                          .select_related('type_traitement', 'medecin')
                          .prefetch_related('lignes').order_by('-date_prescription')):
                prescriptions_medicales.append({
                    'id': presc.id,
                    'date': presc.date_prescription.strftime('%d/%m/%Y %H:%M')
                    if presc.date_prescription else '',
                    'type_traitement': (presc.type_traitement.designation
                                        if presc.type_traitement else '—'),
                    'medecin': presc.medecin.Nom if presc.medecin else '—',
                    'lignes': [
                        {'designation': l.medicament or l.designation if hasattr(l, 'designation') else (l.medicament or '—'),
                         'quantite': l.quantite or '—',
                         'posologie': l.posologie or '—',
                         'frequence': l.frequence or '—',
                         'duree_jours': l.duree_jours}
                        for l in presc.lignes.all()
                    ],
                })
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
            'prescriptions_medicales': prescriptions_medicales,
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

    # Actes médicaux réellement réalisés pendant ce soin (relation M2M).
    if obs.resultat != 'REFUSE':
        ids_actes = []
        for val in (request.POST.getlist('acte_ids') + request.POST.getlist('acte_ids[]')):
            if str(val).strip().isdigit():
                ids_actes.append(int(val))
        # Certains clients envoient une liste JSON ou une valeur séparée par virgules.
        brut = (request.POST.get('actes') or '').strip()
        if brut.startswith('['):
            try:
                import json as _json
                for val in _json.loads(brut):
                    if str(val).strip().isdigit():
                        ids_actes.append(int(val))
            except Exception:
                pass
        elif brut and brut.isdigit():
            ids_actes.append(int(brut))
        if ids_actes:
            qs_actes = ActeMedical.objects.filter(pk__in=set(ids_actes), actif=True)
            if getattr(request.user, 'surcu_id', None) and not request.user.is_superuser:
                qs_actes = qs_actes.filter(
                    Q(sirccussal__in=succursales_accessibles(request.user))
                    | Q(sirccussal__isnull=True))
            from .facturation import creer_prestation_acte_observation
            for acte in qs_actes:
                oa, _cree = ObservationActe.objects.get_or_create(
                    observation=obs, acte=acte,
                    defaults={
                        'patient': t.consultation.patient if t.consultation else None,
                        'consultation': t.consultation,
                        'traitement_infirmier': t,
                        'professionnel': request.user,
                        'date_heure': date_soin,
                        'statut': 'REALISE',
                        'tarif_usd': acte.montant_usd,
                        'tarif_cdf': acte.montant_cdf,
                        'user': request.user,
                        'sirccussal': request.user.surcu or t.sirccussal,
                    })
                try:
                    creer_prestation_acte_observation(oa, user=request.user)
                except Exception:
                    pass

    # Type de traitement applicable pour une prise en charge directe.
    type_id = (request.POST.get('type_traitement_id') or '').strip()
    if type_id.isdigit():
        from .models import TypeTraitement
        tt = TypeTraitement.objects.filter(pk=int(type_id), actif=True).first()
        if tt is not None:
            if getattr(request.user, 'surcu_id', None) and not request.user.is_superuser:
                if tt.sirccussal_id not in (None, request.user.surcu_id):
                    tt = None
        if tt is not None:
            t.type_traitement = tt
            t.save(update_fields=['type_traitement', 'updated_at'])
    try:
        from .models import PrescriptionMedicale
        if not PrescriptionMedicale.objects.filter(consultation=t.consultation).exists():
            from .facturation import creer_prestation_type_traitement_direct
            creer_prestation_type_traitement_direct(t, user=request.user)
    except Exception:
        pass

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


@login_required
def actes_medicaux_liste(request):
    """GET -> actes médicaux actifs du périmètre société pour le multiselect."""
    qs = ActeMedical.objects.filter(actif=True)
    if getattr(request.user, 'surcu_id', None) and not request.user.is_superuser:
        qs = qs.filter(Q(sirccussal__in=succursales_accessibles(request.user))
                       | Q(sirccussal__isnull=True))
    recherche = (request.GET.get('q') or '').strip()
    if recherche:
        qs = qs.filter(Q(libelle__icontains=recherche) | Q(code__icontains=recherche)
                       | Q(categorie__icontains=recherche))
    selectionnes = []
    from .models import ObservationActe, PrescriptionMedicale, PrescriptionLigne
    prescription = None
    if (request.GET.get('prescription_id') or '').isdigit():
        prescription = PrescriptionMedicale.objects.filter(pk=int(request.GET.get('prescription_id'))).first()
    elif (request.GET.get('ligne_id') or '').isdigit():
        ligne = PrescriptionLigne.objects.select_related('prescription').filter(pk=int(request.GET.get('ligne_id'))).first()
        prescription = ligne.prescription if ligne else None
    if prescription is not None:
        selectionnes = list(ObservationActe.objects.filter(
            prescription=prescription).exclude(statut='ANNULE').values_list('acte_id', flat=True))
    return JsonResponse({'actes': [
        {'id': a.id, 'code': a.code, 'libelle': a.libelle, 'categorie': a.categorie or '',
         'montant_usd': float(a.montant_usd or 0), 'montant_cdf': float(a.montant_cdf or 0),
         'mode_facturation': a.mode_facturation} for a in qs[:200]
    ], 'selectionnes': selectionnes}, safe=False)


@login_required
def ordonnance_soins_enregistrer(request):
    """POST -> ordonnance de soins établie par l'infirmier responsable."""
    if request.method != 'POST':
        return JsonResponse({'error': 'Méthode non autorisée.'}, status=405, safe=False)
    if not _est_infirmiere(request.user):
        return JsonResponse({'error': "Ordonnance réservée au service infirmier."}, status=403, safe=False)
    t = TraitementInfirmier.objects.select_related('consultation', 'consultation__patient').filter(
        id=request.POST.get('traitement_id')).first()
    if t is None:
        return JsonResponse({'error': 'Traitement introuvable.'}, status=404, safe=False)
    if not request.user.is_superuser and t.infirmiere_id != request.user.id:
        return JsonResponse({'error': "Ce traitement ne vous est pas affecté."}, status=403, safe=False)
    import json as _json
    produits = request.POST.getlist('produits') + request.POST.getlist('produits[]')
    brut = (request.POST.get('lignes') or '').strip()
    if brut.startswith('['):
        try:
            for item in _json.loads(brut):
                if isinstance(item, dict):
                    produits.append(item)
        except Exception:
            pass
    consultation = t.consultation
    if consultation is None:
        return JsonResponse({'error': 'Consultation introuvable.'}, status=404, safe=False)
    passage = consultation.dernier_passage
    from .models import OrdonnanceSoins, OrdonnanceSoinLigne
    from gestionstock.models import Farticle
    with transaction.atomic():
        ordonnance = OrdonnanceSoins.objects.create(
            patient=consultation.patient, passage=passage, consultation=consultation,
            traitement_infirmier=t, infirmiere=request.user,
            observation=(request.POST.get('observation') or '').strip() or None,
            user=request.user, sirccussal=request.user.surcu or t.sirccussal)
        nb = 0
        for item in produits:
            if isinstance(item, dict):
                pid = item.get('produit_id') or item.get('id')
                designation = (item.get('designation') or '').strip()
                quantite = (item.get('quantite') or '1')
                posologie = (item.get('posologie') or '').strip()
            else:
                pid = str(item).strip()
                designation = ''
                quantite = '1'
                posologie = ''
            produit = None
            if str(pid or '').strip():
                produit = Farticle.objects.filter(article=str(pid).strip()).first()
            if produit is not None:
                designation = designation or produit.designation
            if not designation:
                continue
            OrdonnanceSoinLigne.objects.create(
                ordonnance=ordonnance, produit=produit,
                designation=designation[:255], quantite=str(quantite)[:100],
                posologie=posologie[:255] or None,
                user=request.user, sirccussal=ordonnance.sirccussal)
            nb += 1
    if nb == 0:
        ordonnance.delete()
        return JsonResponse({'error': 'Sélectionnez au moins un produit pour l’ordonnance.'}, status=400, safe=False)
    return JsonResponse({'ok': True, 'id': ordonnance.id,
                         'message': 'Ordonnance de soins enregistrée.',
                         'url_impression': reverse('centremedical:ordonnance_soins_imprimer', args=[ordonnance.id])})


@login_required
def ordonnance_soins_imprimer(request, ordonnance_id):
    from .models import OrdonnanceSoins
    ordonnance = (OrdonnanceSoins.objects.select_related(
        'patient', 'passage', 'consultation', 'infirmiere', 'traitement_infirmier')
        .prefetch_related('lignes').filter(pk=ordonnance_id).first())
    if ordonnance is None:
        return HttpResponse('Ordonnance introuvable.', status=404)
    if not request.user.is_superuser and getattr(request.user, 'surcu_id', None):
        if ordonnance.sirccussal_id not in (None, request.user.surcu_id):
            return HttpResponse('Accès refusé.', status=403)
    succ = getattr(request.user, 'surcu', None)
    return render(request, 'ordonnance_soins.html', {
        'ordonnance': ordonnance, 'succursale': succ,
        'societe': getattr(succ, 'societe', None),
    })


@login_required
def actes_observation_enregistrer(request):
    """Déclaration commune d'actes : prescription globale ou prise en charge directe."""
    if request.method != 'POST':
        return JsonResponse({'error': 'Méthode non autorisée.'}, status=405, safe=False)
    if not _est_infirmiere(request.user):
        return JsonResponse({'error': "Déclaration réservée au service infirmier."}, status=403, safe=False)
    import json as _json
    from .models import (TraitementInfirmier, ObservationInfirmiere, ObservationActe,
                         ActeMedical, PrescriptionMedicale, Consultation, PrescriptionLigne)
    consultation = None
    traitement = None
    prescription = None
    if request.POST.get('traitement_id'):
        traitement = TraitementInfirmier.objects.select_related('consultation').filter(
            pk=request.POST.get('traitement_id')).first()
        if traitement is not None:
            consultation = traitement.consultation
    if request.POST.get('ligne_id'):
        ligne = (PrescriptionLigne.objects.select_related('prescription__consultation')
                 .filter(pk=request.POST.get('ligne_id')).first())
        if ligne and ligne.prescription:
            prescription = ligne.prescription
            consultation = prescription.consultation
    if request.POST.get('prescription_id'):
        prescription = (PrescriptionMedicale.objects.select_related('consultation')
                        .filter(pk=request.POST.get('prescription_id')).first())
        if prescription is not None:
            consultation = prescription.consultation
    if consultation is None and request.POST.get('consultation_id'):
        consultation = Consultation.objects.filter(pk=request.POST.get('consultation_id')).first()
    if consultation is None:
        return JsonResponse({'error': 'Consultation ou traitement introuvable.'}, status=404, safe=False)
    if (getattr(request.user, 'surcu_id', None) and not request.user.is_superuser
            and consultation.sirccussal_id not in (None, request.user.surcu_id)):
        return JsonResponse({'error': 'Consultation hors de votre périmètre.'}, status=403, safe=False)
    if traitement is None or traitement.consultation_id != consultation.id:
        traitement = (TraitementInfirmier.objects.filter(
            consultation=consultation, infirmiere=request.user).order_by('-id').first())
    if traitement is None:
        traitement = TraitementInfirmier.objects.create(
            consultation=consultation, infirmiere=request.user,
            traitement='Prise en charge infirmière', statut='EN_COURS',
            user=request.user, sirccussal=consultation.sirccussal or request.user.surcu)
    if not request.user.is_superuser and traitement.infirmiere_id not in (None, request.user.id):
        return JsonResponse({'error': "Ce traitement n'est pas affecté à votre compte."}, status=403, safe=False)
    from .facturation import consultation_prete_pour_destination, creer_prestation_acte_observation
    if not request.user.is_superuser and not consultation_prete_pour_destination(consultation):
        return JsonResponse({'error': "Prise en charge en attente de validation de la facturation."}, status=403, safe=False)
    ids = []
    for val in (request.POST.getlist('acte_ids') + request.POST.getlist('acte_ids[]')):
        if str(val).strip().isdigit():
            ids.append(int(val))
    brut = (request.POST.get('actes') or '').strip()
    if brut.startswith('['):
        try:
            for val in _json.loads(brut):
                if str(val).strip().isdigit():
                    ids.append(int(val))
        except Exception:
            pass
    elif brut.isdigit():
        ids.append(int(brut))
    if not ids:
        return JsonResponse({'error': 'Sélectionnez au moins un acte médical.'}, status=400, safe=False)
    qs_actes = list(ActeMedical.objects.filter(pk__in=set(ids), actif=True))
    if getattr(request.user, 'surcu_id', None) and not request.user.is_superuser:
        qs_actes = [a for a in qs_actes
                    if a.sirccussal_id is None or a.sirccussal_id == request.user.surcu_id]
    if not qs_actes:
        return JsonResponse({'error': 'Aucun acte valide sélectionné.'}, status=400, safe=False)
    now = timezone.now()
    ids_selection = {a.id for a in qs_actes}
    with transaction.atomic():
        if prescription is not None:
            # Une seule observation globale par prescription : les actes sont
            # rattachés à la prescription entière, jamais dupliqués par ligne.
            existante = (ObservationActe.objects.filter(prescription=prescription)
                         .select_related('observation').exclude(statut='ANNULE').first())
            if existante is not None:
                obs = existante.observation
            else:
                obs = ObservationInfirmiere.objects.create(
                    traitement=traitement, infirmiere=request.user,
                    soin_effectue=(request.POST.get('observation') or '').strip()[:2000]
                    or ('Actes médicaux — prescription #%s' % prescription.pk),
                    resultat='REALISE', date_soin=now, user_id=request.user.id,
                    sirccussal=request.user.surcu or traitement.sirccussal)
            # Retrait sécurisé des actes décochés non déjà facturés.
            if str(request.POST.get('remplacer') or '') == '1':
                from .models import PrestationFacturable
                for oa in ObservationActe.objects.filter(prescription=prescription).exclude(statut='ANNULE'):
                    if oa.acte_id in ids_selection:
                        continue
                    sid = 'OBS%s-ACTE%s' % (oa.observation_id, oa.acte_id)
                    if PrestationFacturable.objects.filter(source_type='ACTE', source_id=sid).exists():
                        continue
                    oa.delete()
            cree = 0
            for acte in qs_actes:
                if ObservationActe.objects.filter(prescription=prescription, acte=acte).exclude(statut='ANNULE').exists():
                    continue
                oa, created = ObservationActe.objects.get_or_create(
                    observation=obs, acte=acte,
                    defaults={'prescription': prescription, 'patient': consultation.patient,
                              'consultation': consultation, 'traitement_infirmier': traitement,
                              'professionnel': request.user, 'date_heure': now, 'statut': 'REALISE',
                              'tarif_usd': acte.montant_usd, 'tarif_cdf': acte.montant_cdf,
                              'user': request.user,
                              'sirccussal': request.user.surcu or traitement.sirccussal})
                if oa.prescription_id is None:
                    oa.prescription = prescription
                    oa.save(update_fields=['prescription', 'updated_at'])
                if created:
                    try:
                        creer_prestation_acte_observation(oa, user=request.user)
                    except Exception:
                        pass
                    cree += 1
        else:
            obs = ObservationInfirmiere.objects.create(
                traitement=traitement, infirmiere=request.user,
                soin_effectue=(request.POST.get('observation') or '').strip()[:2000] or 'Actes médicaux déclarés',
                resultat='REALISE', date_soin=now, user_id=request.user.id,
                sirccussal=request.user.surcu or traitement.sirccussal)
            cree = 0
            for acte in qs_actes:
                oa, created = ObservationActe.objects.get_or_create(
                    observation=obs, acte=acte,
                    defaults={'patient': consultation.patient, 'consultation': consultation,
                              'traitement_infirmier': traitement, 'professionnel': request.user,
                              'date_heure': now, 'statut': 'REALISE',
                              'tarif_usd': acte.montant_usd, 'tarif_cdf': acte.montant_cdf,
                              'user': request.user,
                              'sirccussal': request.user.surcu or traitement.sirccussal})
                try:
                    creer_prestation_acte_observation(oa, user=request.user)
                except Exception:
                    pass
                cree += 1
    return JsonResponse({'ok': True, 'message': 'Actes médicaux enregistrés (%s).' % cree,
                         'observation_id': obs.id, 'nb_actes': cree})
