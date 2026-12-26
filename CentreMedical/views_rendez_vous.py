# -*- coding: utf-8 -*-
"""VUES DU SYSTÈME DE RENDEZ-VOUS (tâche rendez-vous, étapes 1 à 3).

Un seul jeu d'endpoints sert les trois interfaces : le bouton du traitement de
consultation, la page « Rendez-vous » du médecin et l'onglet de la réception /
triage. Aucune seconde table, aucun second circuit d'affectation : la venue
créée depuis un rendez-vous reste un `Passage` ordinaire, relié par
`Passage.rendez_vous`.
"""
from datetime import datetime

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Prefetch, Q
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_POST

from parametrage.models import filtrer_par_societe

from .models import (Consultation, ConsultationEtape, Medecin, MotifPassage,
                     Passage, RendezVous, ServiceSoin,
                     STATUTS_RENDEZ_VOUS_ACTIFS)
from .rendez_vous import (construire_contexte_rendez_vous, etape_courante,
                          filtrer_rendez_vous, libelle_etape,
                          medecins_accessibles, patients_accessibles,
                          scope_rendez_vous, verifier_quota)
from .views import (_creer_etapes_consultation, _donnees_requete_transfert,
                    _medecin_connecte, _nombre_normalise,
                    _numero_fiche_patient, _refus_si_poste_non_autorise,
                    session_active)

POSTES_RENDEZ_VOUS = ('MEDECIN', 'RECEPTION', 'AFFECTATION')
POSTES_AFFECTATION_RDV = ('RECEPTION', 'AFFECTATION')


def _refus_acces(request):
    return _refus_si_poste_non_autorise(
        request, POSTES_RENDEZ_VOUS,
        "au MÉDECIN, à la RÉCEPTION ou au TRIAGE", 'MÉDECIN')


def _txt(valeur):
    """Valeur de formulaire en texte : accepte aussi un entier JSON."""
    return str(valeur).strip() if valeur is not None else ''


def _date(valeur):
    try:
        return datetime.strptime(_txt(valeur), '%Y-%m-%d').date()
    except (ValueError, TypeError):
        return None


def _heure(valeur):
    brut = _txt(valeur)
    if not brut:
        return None
    for format_ in ('%H:%M', '%H:%M:%S'):
        try:
            return datetime.strptime(brut, format_).time()
        except (ValueError, TypeError):
            continue
    return None


def _erreur(message, status=400):
    return JsonResponse({'ok': False, 'error': message}, status=status)


def _resoudre_patient_consultation(request, donnees):
    """Patient et consultation cohérents, ou une erreur explicite.

    Trois cas autorisés par le cahier des charges : consultation (le patient
    en découle), patient seul, ou aucun des deux. Une consultation d'un autre
    patient que celui envoyé est refusée AVANT toute écriture.
    """
    consultation = None
    consultation_id = _txt(donnees.get('consultation_id'))
    if consultation_id:
        consultation = (Consultation.objects
                        .select_related('patient')
                        .filter(pk=consultation_id)
                        .first())
        if consultation is None:
            return None, None, "Consultation introuvable."
        from .views import _refus_si_hors_societe
        refus = _refus_si_hors_societe(request.user, consultation,
                                       'Cette consultation')
        if refus:
            return None, None, refus

    patient = None
    patient_id = _txt(donnees.get('patient_id'))
    if patient_id:
        patient = patients_accessibles(request.user).filter(pk=patient_id).first()
        if patient is None:
            return None, None, "Patient introuvable ou non autorisé."

    if consultation is not None:
        if patient is None:
            patient = consultation.patient
        elif consultation.patient_id and consultation.patient_id != patient.id:
            return None, None, ("Le patient sélectionné ne correspond pas à "
                                "celui de la consultation.")
    return patient, consultation, None


def _resoudre_medecin(request, donnees):
    """Médecin du rendez-vous. Un praticien ne programme que pour lui-même."""
    medecin_id = _txt(donnees.get('medecin_id'))
    medecin = None
    if medecin_id:
        medecin = medecins_accessibles(request.user).filter(pk=medecin_id).first()
        if medecin is None:
            return None, "Médecin introuvable ou non autorisé."
    connecte = _medecin_connecte(request)
    if session_active(request) == 'MEDECIN':
        # Un médecin programme SES rendez-vous ; l'écran de réception, lui,
        # peut choisir un praticien dans son périmètre.
        if medecin is not None and connecte is not None \
                and medecin.id != connecte.id and not request.user.is_superuser:
            return None, ("Un médecin ne peut programmer un rendez-vous que "
                          "pour lui-même.")
        if medecin is None:
            medecin = connecte
    return medecin, None


def _etape_pour(consultation, donnees):
    """Étape courante (ou celle désignée par l'écran) et son libellé figé."""
    if consultation is None:
        libelle = _txt(donnees.get('etape_libelle'))[:150]
        return None, libelle or None
    etape_id = _txt(donnees.get('etape_id'))
    etape = None
    if etape_id:
        etape = (ConsultationEtape.objects
                 .filter(pk=etape_id, consultation=consultation)
                 .select_related('etape').first())
    if etape is None:
        etape = etape_courante(consultation)
    libelle = (libelle_etape(etape) or '').strip()[:150] or None
    return etape, libelle


def _peut_gerer(request, rdv):
    """Un médecin ne modifie que SES rendez-vous ; les autres postes, le périmètre."""
    if request.user.is_superuser:
        return True
    if session_active(request) != 'MEDECIN':
        return True
    connecte = _medecin_connecte(request)
    if connecte is not None and rdv.medecin_id == connecte.id:
        return True
    return rdv.medecin_id is None and rdv.user_id == request.user.id


@login_required
def rendez_vous_page(request):
    refus = _refus_acces(request)
    if refus:
        raise PermissionDenied(refus)
    context = construire_contexte_rendez_vous(request)
    poste = session_active(request)
    context['peut_affecter_rdv'] = poste in POSTES_AFFECTATION_RDV
    context['peut_choisir_medecin_rdv'] = poste in POSTES_AFFECTATION_RDV
    context['medecin_connecte_rdv'] = _medecin_connecte(request)
    return render(request, 'rendez_vous.html', context)


@login_required
def rendez_vous_data(request):
    """Source DataTables serveur : pagination et recherche côté backend."""
    refus = _refus_acces(request)
    if refus:
        return JsonResponse({'ok': False, 'error': refus}, status=403)

    base = (scope_rendez_vous(request.user)
            .select_related('patient', 'consultation', 'medecin')
            .prefetch_related(Prefetch(
                'passages',
                queryset=Passage.objects.select_related(
                    'medecin', 'consultation', 'consultation__service_soin')
                .prefetch_related('consultation__passages__service_soin')
                .order_by('-id'))))
    qs = filtrer_rendez_vous(base, request.GET)
    total = base.count()
    filtre = qs.count()

    try:
        debut = max(0, int(request.GET.get('start') or 0))
        longueur = int(request.GET.get('length') or 25)
    except (TypeError, ValueError):
        debut, longueur = 0, 25
    if longueur == 0:
        longueur = 25
    # `-1` (menu « Tous ») rend TOUTES les lignes filtrées : la table n'a pas
    # de plafond arbitraire de 500, contrairement à l'ancienne pagination.
    lignes_qs = qs.order_by('date_rdv', 'heure_rdv', 'id')
    lignes_qs = (lignes_qs[debut:] if longueur < 0
                 else lignes_qs[debut:debut + longueur])

    poste = session_active(request)
    peut_affecter = poste in POSTES_AFFECTATION_RDV
    peut_modifier = poste in POSTES_RENDEZ_VOUS
    medecin_connecte = (_medecin_connecte(request)
                        if poste == 'MEDECIN' else None)

    def peut_gerer_ligne(rdv):
        # Calculé SANS requête par ligne : la fiche du médecin est lue une fois.
        if request.user.is_superuser or poste != 'MEDECIN':
            return True
        if medecin_connecte is not None and rdv.medecin_id == medecin_connecte.id:
            return True
        return rdv.medecin_id is None and rdv.user_id == request.user.id

    lignes = []
    for rdv in lignes_qs:
        passages = list(rdv.passages.all())
        passage = passages[0] if passages else None
        consultation = passage.consultation if passage else None
        module = ''
        if consultation is not None:
            from .views import (_consultation_est_medecine_travail,
                                _parcours_medecine_travail)
            if _consultation_est_medecine_travail(consultation):
                module = _parcours_medecine_travail(consultation) or 'APTITUDE'
        lignes.append({
            'id': rdv.id,
            'patient': rdv.patient.nom if rdv.patient else '—',
            'consultation': rdv.consultation_id or '',
            'passage_id': passage.id if passage else '',
            'consultation_liee_id': consultation.id if consultation else '',
            'consultation_module': module,
            'peut_voir_consultation': bool(
                rdv.statut == 'HONORE' and passage and consultation
                and (request.user.is_superuser or poste == 'MEDECIN')),
            'motif': rdv.motif or '',
            'date_rdv': rdv.date_rdv.strftime('%d/%m/%Y') if rdv.date_rdv else '',
            'date_iso': rdv.date_rdv.isoformat() if rdv.date_rdv else '',
            'heure_rdv': rdv.heure_rdv.strftime('%H:%M') if rdv.heure_rdv else '',
            'medecin': ('Dr ' + rdv.medecin.Nom) if rdv.medecin else '—',
            'medecin_id': rdv.medecin_id or '',
            'etape': rdv.etape_libelle or '—',
            'statut': rdv.get_statut_display(),
            'statut_code': rdv.statut,
            'affecte_a': ('Dr ' + passage.medecin.Nom)
                          if passage and passage.medecin else '—',
            'cree_le': timezone.localtime(rdv.created_at).strftime('%d/%m/%Y %H:%M')
                        if rdv.created_at else '',
            'peut_modifier': (peut_modifier and rdv.statut != 'ANNULE'
                              and peut_gerer_ligne(rdv)),
            'peut_annuler': (rdv.statut != 'ANNULE' and passage is None
                             and peut_gerer_ligne(rdv)),
            'peut_affecter': (peut_affecter and rdv.statut != 'ANNULE'
                              and passage is None),
        })
    try:
        draw = int(request.GET.get('draw') or 0)
    except (TypeError, ValueError):
        draw = 0
    return JsonResponse({
        'draw': draw,
        'recordsTotal': total,
        'recordsFiltered': filtre,
        'data': lignes,
    })


@login_required
@require_POST
def rendez_vous_creer(request):
    refus = _refus_acces(request)
    if refus:
        return _erreur(refus, 403)
    donnees = _donnees_requete_transfert(request)
    if donnees is None:
        return _erreur("Requête invalide.")

    date_rdv = _date(donnees.get('date_rdv'))
    if date_rdv is None:
        return _erreur("La date du rendez-vous est obligatoire.")
    patient, consultation, erreur = _resoudre_patient_consultation(request,
                                                                   donnees)
    if erreur:
        return _erreur(erreur)
    medecin, erreur = _resoudre_medecin(request, donnees)
    if erreur:
        return _erreur(erreur)
    etape, etape_libelle = _etape_pour(consultation, donnees)

    try:
        with transaction.atomic():
            # Verrou sur la fiche praticien : deux créations simultanées ne
            # peuvent pas lire le même compteur et dépasser le quota ensemble.
            if medecin is not None:
                medecin = Medecin.objects.select_for_update().get(pk=medecin.pk)
                ok, message, _ = verifier_quota(medecin, date_rdv)
                if not ok:
                    return _erreur(message)
            rdv = RendezVous.objects.create(
                patient=patient,
                consultation=consultation,
                motif=_txt(donnees.get('motif')) or None,
                date_rdv=date_rdv,
                heure_rdv=_heure(donnees.get('heure_rdv')),
                medecin=medecin,
                etape=etape,
                etape_libelle=etape_libelle,
                user=request.user,
                sirccussal=(consultation.sirccussal if consultation
                            else getattr(request.user, 'surcu', None)),
            )
    except Exception as exc:  # message lisible plutôt qu'une page 500
        return _erreur("Le rendez-vous n'a pas pu être enregistré : %s" % exc)
    return JsonResponse({
        'ok': True,
        'id': rdv.id,
        'message': "Rendez-vous enregistré pour le %s."
                   % date_rdv.strftime('%d/%m/%Y'),
    })


@login_required
@require_POST
def rendez_vous_modifier(request):
    refus = _refus_acces(request)
    if refus:
        return _erreur(refus, 403)
    donnees = _donnees_requete_transfert(request)
    if donnees is None:
        return _erreur("Requête invalide.")
    rdv_id = donnees.get('id') or donnees.get('rendez_vous_id')
    try:
        with transaction.atomic():
            rdv = (scope_rendez_vous(request.user)
                   .select_for_update()
                   .filter(pk=rdv_id).first())
            if rdv is None:
                return _erreur("Rendez-vous introuvable.")
            if not _peut_gerer(request, rdv):
                return _erreur("Vous ne pouvez modifier que vos propres "
                               "rendez-vous.", 403)
            if rdv.statut == 'ANNULE':
                return _erreur("Un rendez-vous annulé ne se modifie plus.")

            date_rdv = _date(donnees.get('date_rdv')) or rdv.date_rdv
            if not date_rdv:
                return _erreur("La date du rendez-vous est obligatoire.")
            medecin_id = _txt(donnees.get('medecin_id'))
            medecin = rdv.medecin
            if medecin_id:
                medecin = medecins_accessibles(request.user).filter(
                    pk=medecin_id).first()
                if medecin is None:
                    return _erreur("Médecin introuvable ou non autorisé.")
            if (session_active(request) == 'MEDECIN' and medecin is not None):
                connecte = _medecin_connecte(request)
                if (not request.user.is_superuser and connecte is not None
                        and medecin.id != connecte.id):
                    return _erreur("Un médecin ne peut modifier que ses propres "
                                   "rendez-vous.", 403)
            if medecin is not None:
                medecin = Medecin.objects.select_for_update().get(pk=medecin.pk)
                ok, message, _ = verifier_quota(medecin, date_rdv,
                                                exclure_id=rdv.pk)
                if not ok:
                    return _erreur(message)

            rdv.date_rdv = date_rdv
            if 'heure_rdv' in donnees:
                rdv.heure_rdv = _heure(donnees.get('heure_rdv'))
            if 'motif' in donnees:
                rdv.motif = _txt(donnees.get('motif')) or None
            rdv.medecin = medecin
            rdv.modifie_par = request.user
            rdv.save()
    except Exception as exc:
        return _erreur("La modification a échoué : %s" % exc)
    return JsonResponse({'ok': True, 'message': "Rendez-vous modifié."})


@login_required
@require_POST
def rendez_vous_annuler(request):
    refus = _refus_acces(request)
    if refus:
        return _erreur(refus, 403)
    donnees = _donnees_requete_transfert(request)
    if donnees is None:
        return _erreur("Requête invalide.")
    rdv_id = donnees.get('id') or donnees.get('rendez_vous_id')
    with transaction.atomic():
        rdv = (scope_rendez_vous(request.user)
               .select_for_update().filter(pk=rdv_id).first())
        if rdv is None:
            return _erreur("Rendez-vous introuvable.")
        if not _peut_gerer(request, rdv):
            return _erreur("Vous ne pouvez annuler que vos propres "
                           "rendez-vous.", 403)
        if rdv.passages.exists():
            return _erreur("Ce rendez-vous a déjà donné lieu à un passage : "
                           "il ne peut plus être annulé.")
        rdv.statut = 'ANNULE'
        rdv.motif_annulation = (_txt(donnees.get('motif'))[:250]
                                or None)
        rdv.annule_par = request.user
        rdv.date_annulation = timezone.now()
        rdv.save(update_fields=['statut', 'motif_annulation', 'annule_par',
                                'date_annulation', 'updated_at'])
    return JsonResponse({'ok': True, 'message': "Rendez-vous annulé."})


def _consultation_pour_passage(rdv, patient, medecin, user, service_soin=None):
    """Consultation à utiliser pour la venue, avec les règles du passage normal.

    * rendez-vous lié à une consultation ouverte DU MÊME SERVICE -> elle est
      reprise ;
    * service différent -> une consultation ouverte de ce service est cherchée,
      sinon un nouvel épisode est créé ;
    * rendez-vous lié à une consultation clôturée -> refus explicite.
    """
    if rdv.consultation_id:
        if rdv.consultation.statut == 'TERMINEE':
            return None, ("La consultation d'origine est clôturée. Rouvrez-la "
                          "depuis le dossier du patient avant d'affecter ce "
                          "rendez-vous.")
        if (service_soin is None
                or rdv.consultation.service_soin_id == service_soin.id):
            return rdv.consultation, None

    qs = (Consultation.objects
          .filter(patient=patient, statut='EN_COURS')
          .filter(Q(sirccussal=rdv.sirccussal_id)
                  if rdv.sirccussal_id
                  else Q(sirccussal__isnull=True)))
    if service_soin is not None:
        qs = qs.filter(service_soin=service_soin)
    ouverte = qs.order_by('-created_at').first()
    if ouverte is not None:
        return ouverte, None

    parent = (rdv.consultation if rdv.consultation_id else
              Consultation.objects.filter(patient=patient)
              .order_by('-created_at').first())
    consultation = Consultation.objects.create(
        patient=patient,
        medecin=medecin,
        service_soin=service_soin,
        numeFiche=_numero_fiche_patient(patient) if patient else '',
        parent=parent,
        sirccussal=(rdv.sirccussal or getattr(user, 'surcu', None)),
        user=user,
    )
    try:
        _creer_etapes_consultation(consultation)
    except Exception:
        pass
    return consultation, None


@login_required
@require_POST
def rendez_vous_affecter(request):
    """Affecte un rendez-vous : crée la VENUE (Passage) et la relie au RDV."""
    poste = session_active(request)
    if poste not in POSTES_AFFECTATION_RDV:
        return _erreur("Action réservée à la RÉCEPTION et au TRIAGE.", 403)
    donnees = _donnees_requete_transfert(request)
    if donnees is None:
        return _erreur("Requête invalide.")

    with transaction.atomic():
        rdv = (scope_rendez_vous(request.user)
               .select_for_update(of=('self',))
               .select_related('patient', 'consultation', 'sirccussal')
               .filter(pk=_txt(donnees.get('id') or donnees.get('rendez_vous_id')))
               .first())
        if rdv is None:
            return _erreur("Rendez-vous introuvable.")
        if rdv.statut == 'ANNULE':
            return _erreur("Un rendez-vous annulé ne peut pas être affecté.")
        if rdv.passages.exists():
            return _erreur("Ce rendez-vous a déjà été affecté : aucun doublon "
                           "de passage n'est créé.")

        medecin_id = _txt(donnees.get('medecin_id'))
        medecin = medecins_accessibles(request.user).filter(
            pk=medecin_id).first() if medecin_id else None
        if medecin is None:
            return _erreur("Choisissez le médecin destinataire.")

        patient = rdv.patient
        patient_id = _txt(donnees.get('patient_id'))
        if patient is None and patient_id:
            patient = patients_accessibles(request.user).filter(
                pk=patient_id).first()
        if patient is None:
            return _erreur("Ce rendez-vous n'a pas de patient : sélectionnez "
                           "le patient avant de l'affecter.")

        # SERVICE DE LA VENUE : même source et même validation que le
        # formulaire de passage. Vide = service de la consultation reprise.
        service_soin = None
        service_id = _txt(donnees.get('service_soin'))
        if not service_id:
            return _erreur("Choisissez le service de soins.")
        service_soin = (filtrer_par_societe(ServiceSoin.objects, request.user)
                        .filter(pk=service_id, actif=True).first())
        if service_soin is None:
            return _erreur("Service de soins introuvable ou non autorisé.")

        consultation, erreur = _consultation_pour_passage(
            rdv, patient, medecin, request.user, service_soin=service_soin)
        if erreur:
            return _erreur(erreur)

        motif = None
        motif_id = _txt(donnees.get('motif_id'))
        if not motif_id:
            return _erreur("Choisissez le motif du passage.")
        motif = (filtrer_par_societe(MotifPassage.objects, request.user)
                 .filter(pk=motif_id).first())
        if motif is None:
            return _erreur("Motif de passage introuvable.")

        passage = Passage.objects.create(
            consultation=consultation,
            patient=patient,
            motif=motif,
            plainte=((_txt(donnees.get('plainte')) or rdv.motif or '')[:2000]
                     or None),
            motif_precision=(_txt(donnees.get('motif_precision'))[:250] or None),
            date_arrivee=timezone.localdate(),
            heure_arrivee=timezone.localtime().time().replace(microsecond=0),
            medecin=medecin,
            service_soin=service_soin or consultation.service_soin,
            temperature=_nombre_normalise(donnees.get('temperature')),
            tention=_nombre_normalise(donnees.get('tention')),
            poids=_nombre_normalise(donnees.get('poids')),
            taille=_nombre_normalise(donnees.get('taille')),
            pouls=_nombre_normalise(donnees.get('pouls')),
            saturation=_nombre_normalise(donnees.get('saturation')),
            frequence_respiratoire=_nombre_normalise(
                donnees.get('frequence_respiratoire')),
            etat_general=(_txt(donnees.get('etat_general'))[:250] or None),
            niveau_douleur=(_txt(donnees.get('niveau_douleur')) or None),
            niveau_urgence=(_txt(donnees.get('niveau_urgence')) or 'FAIBLE'),
            rendez_vous=rdv,
            sirccussal=(rdv.sirccussal or getattr(request.user, 'surcu', None)),
            user=request.user,
        )
        consultation.medecin = medecin
        consultation.infirmiere = None
        consultation.save(update_fields=['medecin', 'infirmiere', 'updated_at'])
        try:
            _creer_etapes_consultation(consultation)
        except Exception:
            pass

        rdv.statut = 'HONORE'
        rdv.consultation = consultation
        rdv.modifie_par = request.user
        rdv.save(update_fields=['statut', 'consultation', 'modifie_par',
                                'updated_at'])

    return JsonResponse({
        'ok': True,
        'message': "Rendez-vous affecté au Dr %s ; passage n°%s enregistré."
                   % (medecin.Nom, passage.id),
        'passage_id': passage.id,
        'consultation_id': consultation.id,
    })
