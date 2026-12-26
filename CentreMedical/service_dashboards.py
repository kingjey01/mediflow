# -*- coding: utf-8 -*-
"""TABLEAUX DE BORD RÉCEPTION, TRIAGE ET PRISE EN CHARGE.

Un seul module pour les trois postes. Les cartes et leurs listes détaillées
lisent les MÊMES fonctions : un nombre affiché ne peut pas ouvrir une liste
qui ne lui correspond pas.

Aucun statut nouveau n'est inventé. Les définitions s'appuient sur les
opérations réellement enregistrées (`Patient`, `Passage`, `Consultation`,
`RendezVous`, `ConsommationAccessoire`, `TransfertProduitService`).
"""
from datetime import timedelta

from django.db.models import Count, Q, Sum
from django.utils import timezone

from gestionstock.models import Farticle
from parametrage.models import succursales_accessibles

from .models import (Caisse, Consultation, ConsommationAccessoire,
                     ObservationInfirmiere, Patient, Passage,
                     PrescriptionMedicale, RendezVous, ServiceSoin,
                     TransfertProduitService, historique_Transfert)

# Champs de signes vitaux qui prouvent qu'un triage a été fait.
CHAMPS_VITAUX = ('temperature', 'tention', 'poids', 'pouls',
                 'saturation', 'frequence_respiratoire', 'etat_general')


def _scope(qs, user):
    if getattr(user, 'surcu_id', None):
        return qs.filter(
            Q(sirccussal__in=succursales_accessibles(user))
            | Q(sirccussal__isnull=True))
    return qs


def _jour():
    return timezone.localdate()


def _date_param(valeur):
    try:
        from datetime import datetime
        return datetime.strptime((valeur or '').strip(), '%Y-%m-%d').date()
    except (TypeError, ValueError):
        return None


def _passages_jour(user):
    return _scope(Passage.objects.filter(date_arrivee=_jour())
                  .select_related('patient', 'patient__categorie_malade',
                                  'consultation', 'consultation__medecin',
                                  'consultation__service_soin',
                                  'medecin', 'service_soin', 'motif', 'user'),
                  user)


def _consultations_jour(user):
    return _scope(Consultation.objects.filter(
        created_at__date=_jour()).select_related(
            'patient', 'patient__categorie_malade', 'medecin',
            'service_soin', 'infirmiere'), user)


def _consommations_jour(user):
    return _scope(ConsommationAccessoire.objects.filter(
        date__date=_jour(), annulee=False).select_related(
            'patient', 'article', 'transfert', 'transfert__service',
            'user'), user)


def _prescriptions_jour(user):
    return _scope(PrescriptionMedicale.objects.filter(
        date_prescription__date=_jour(),
        consultation__patient__isnull=False).select_related(
            'consultation', 'consultation__patient',
            'consultation__patient__categorie_malade',
            'consultation__service_soin', 'consultation__medecin',
            'medecin', 'infirmiere'), user)


def _prescriptions_infirmiere_jour(user):
    from .facturation import filtrer_prescriptions_prete_infirmier
    return filtrer_prescriptions_prete_infirmier(
        _prescriptions_jour(user).filter(infirmiere__isnull=False))


def _observations_jour(user):
    return _scope(ObservationInfirmiere.objects.filter(
        date_soin__date=_jour()).select_related(
            'infirmiere', 'traitement',
            'traitement__consultation',
            'traitement__consultation__patient'), user)


def _rdv_jour(user):
    return _scope(RendezVous.objects.filter(date_rdv=_jour())
                  .select_related('patient', 'medecin'), user)


def _categorie(qs, categorie, prefixe='patient'):
    if not categorie:
        return qs
    champ = '%s__categorie_malade' % prefixe
    if categorie == 'none':
        return qs.filter(**{champ + '__isnull': True})
    return qs.filter(**{champ + '_id': categorie})


def _filtre_commun(qs, filtres, prefixe='patient'):
    if filtres.get('categorie'):
        qs = _categorie(qs, filtres['categorie'], prefixe)
    if filtres.get('agent'):
        qs = qs.filter(user_id=filtres['agent'])
    if filtres.get('service'):
        if prefixe == 'patient':
            qs = qs.filter(service_soin_id=filtres['service'])
        else:
            qs = qs.filter(service_soin_id=filtres['service'])
    return qs


# ---------------------------------------------------------------------------
# Réception
# ---------------------------------------------------------------------------

def reception_stats(user):
    jour = _jour()
    passages = _passages_jour(user)
    patients_jour = _scope(Patient.objects.filter(
        Q(date=jour) | Q(created_at__date=jour)), user)
    historique = _scope(Patient.objects.all(), user)
    rdv = _rdv_jour(user)
    non_orientes = passages.filter(
        Q(medecin__isnull=True)
        & Q(service_soin__isnull=True)
        & Q(consultation__medecin__isnull=True)
        & Q(consultation__service_soin__isnull=True))
    return {
        'profil_stats': 'RECEPTION',
        'reception_patients_jour': patients_jour.count(),
        'reception_consultations_jour': _consultations_jour(user).count(),
        'reception_historique': historique.count(),
        'reception_rdv_jour': rdv.count(),
        'reception_rdv_honores': rdv.filter(statut='HONORE').count(),
        'reception_rdv_attente': rdv.filter(statut='PLANIFIE').count(),
        'reception_rdv_annules': rdv.filter(
            statut__in=('ANNULE', 'NON_HONORE')).count(),
        'reception_non_orientes': non_orientes.count(),
    }


def reception_lignes(cle, user, filtres):
    jour = _jour()
    if cle == 'reception_patients_jour':
        qs = _scope(Patient.objects.filter(
            Q(date=jour) | Q(created_at__date=jour)), user)
        qs = _categorie(qs, filtres.get('categorie'))
        return [{
            'id': p.id, 'patient': p.nom or '',
            'dossier': (p.email or '').strip(),
            'sexe': p.sexe_libelle, 'telephone': p.telephone or '',
            'categorie': p.categorie_affichage,
            'date': p.date.strftime('%d/%m/%Y') if p.date else '—',
        } for p in qs.select_related('categorie_malade').order_by('-date', '-id')]
    if cle == 'reception_consultations_jour':
        qs = _consultations_jour(user)
        qs = _categorie(qs, filtres.get('categorie'))
        return [{
            'patient': c.patient.nom if c.patient else '—',
            'categorie': c.patient.categorie_affichage if c.patient else '—',
            'service': c.service_soin.designation if c.service_soin else '—',
            'medecin': c.medecin.Nom if c.medecin else '—',
            'date': timezone.localtime(c.created_at).strftime('%d/%m/%Y %H:%M'),
        } for c in qs.select_related('patient', 'service_soin', 'medecin')
            .order_by('-created_at')[:2000]]
    if cle == 'reception_historique':
        qs = _scope(Patient.objects.all(), user)
        qs = _categorie(qs, filtres.get('categorie'))
        debut = _date_param(filtres.get('date_debut'))
        fin = _date_param(filtres.get('date_fin'))
        if debut:
            qs = qs.filter(Q(date__gte=debut)
                           | Q(date__isnull=True, created_at__date__gte=debut))
        if fin:
            qs = qs.filter(Q(date__lte=fin)
                           | Q(date__isnull=True, created_at__date__lte=fin))
        return [{
            'id': p.id, 'patient': p.nom or '',
            'dossier': (p.email or '').strip(),
            'sexe': p.sexe_libelle, 'telephone': p.telephone or '',
            'categorie': p.categorie_affichage,
            'date': p.date.strftime('%d/%m/%Y') if p.date else '—',
        } for p in qs.select_related('categorie_malade').order_by('-date', '-id')[:2000]]
    if cle in ('reception_rdv_jour', 'reception_rdv_honores',
               'reception_rdv_attente', 'reception_rdv_annules'):
        qs = _rdv_jour(user)
        qs = _categorie(qs, filtres.get('categorie'))
        if cle == 'reception_rdv_honores':
            qs = qs.filter(statut='HONORE')
        elif cle == 'reception_rdv_attente':
            qs = qs.filter(statut='PLANIFIE')
        elif cle == 'reception_rdv_annules':
            qs = qs.filter(statut__in=('ANNULE', 'NON_HONORE'))
        return [{
            'date': r.date_rdv.strftime('%d/%m/%Y'),
            'heure': r.heure_rdv.strftime('%H:%M') if r.heure_rdv else '—',
            'patient': r.patient.nom if r.patient else '—',
            'medecin': r.medecin.Nom if r.medecin else '—',
            'statut': r.get_statut_display(),
            'motif': r.motif or '—',
        } for r in qs.order_by('heure_rdv', 'id')[:2000]]
    if cle == 'reception_non_orientes':
        qs = _passages_jour(user).filter(
            Q(medecin__isnull=True)
            & Q(service_soin__isnull=True)
            & Q(consultation__medecin__isnull=True)
            & Q(consultation__service_soin__isnull=True))
        qs = _categorie(qs, filtres.get('categorie'))
        return [{
            'date': p.date_arrivee.strftime('%d/%m/%Y'),
            'heure': p.heure_arrivee.strftime('%H:%M') if p.heure_arrivee else '—',
            'patient': p.patient.nom if p.patient else '—',
            'categorie': p.patient.categorie_affichage if p.patient else '—',
            'motif': p.motif.designation if p.motif else '—',
        } for p in qs.order_by('heure_arrivee', 'id')[:2000]]
    return []


# ---------------------------------------------------------------------------
# Triage (poste AFFECTATION)
# ---------------------------------------------------------------------------

def _a_une_evaluation(passage):
    return any((getattr(passage, champ, None) or '').strip()
               for champ in CHAMPS_VITAUX)




def _passages_triage_jour(user):
    from .facturation import passage_transition_financiere_autorisee
    qs = _passages_jour(user).prefetch_related('factures')
    return [p for p in qs if passage_transition_financiere_autorisee(p)]


def triage_stats(user):
    passages = list(_passages_triage_jour(user))
    evalues = [p for p in passages if _a_une_evaluation(p)]
    affectes = [p for p in passages
                if p.medecin_id or p.service_soin_id]
    non_orientes = [p for p in evalues
                    if not p.medecin_id and not p.service_soin_id]
    reorientations = _scope(historique_Transfert.objects.filter(
        created_at__date=_jour()), user)
    return {
        'profil_stats': 'TRIAGE',
        'triage_attente': sum(1 for p in passages
                              if not _a_une_evaluation(p)
                              and not p.medecin_id and not p.service_soin_id),
        'triage_evalues': len(evalues),
        'triage_pris_en_charge': len(affectes),
        'triage_affectes_service': sum(1 for p in passages if p.service_soin_id),
        'triage_affectes_medecin': sum(1 for p in passages if p.medecin_id),
        'triage_evalues_non_orientes': len(non_orientes),
        'triage_affectations_jour': len(affectes),
        'triage_reorientations': reorientations.count(),
        'triage_par_service': len({p.service_soin_id for p in passages
                                   if p.service_soin_id}),
        'triage_par_medecin': len({p.medecin_id for p in passages
                                   if p.medecin_id}),
    }


def triage_lignes(cle, user, filtres):
    passages = list(_passages_triage_jour(user))
    if cle == 'triage_attente':
        passages = [p for p in passages
                    if not _a_une_evaluation(p)
                    and not p.medecin_id and not p.service_soin_id]
    elif cle == 'triage_evalues':
        passages = [p for p in passages if _a_une_evaluation(p)]
    elif cle == 'triage_pris_en_charge':
        passages = [p for p in passages if p.medecin_id or p.service_soin_id]
    elif cle == 'triage_affectes_service':
        passages = [p for p in passages if p.service_soin_id]
    elif cle == 'triage_affectes_medecin':
        passages = [p for p in passages if p.medecin_id]
    elif cle == 'triage_evalues_non_orientes':
        passages = [p for p in passages if _a_une_evaluation(p)
                    and not p.medecin_id and not p.service_soin_id]
    elif cle == 'triage_affectations_jour':
        passages = [p for p in passages if p.medecin_id or p.service_soin_id]
    elif cle == 'triage_historique':
        qs = _scope(Passage.objects.all().select_related(
            'patient', 'medecin', 'service_soin', 'motif'), user)
        return [{
            'date': p.date_arrivee.strftime('%d/%m/%Y'),
            'patient': p.patient.nom if p.patient else '—',
            'medecin': p.medecin.Nom if p.medecin else '—',
            'service': p.service_soin.designation if p.service_soin else '—',
            'motif': p.motif.designation if p.motif else '—',
        } for p in qs.order_by('-date_arrivee', '-id')[:2000]]
    elif cle == 'triage_par_service':
        compte = {}
        for p in passages:
            if not p.service_soin_id:
                continue
            nom = p.service_soin.designation or 'Non renseigné'
            compte[nom] = compte.get(nom, 0) + 1
        return [{'service': nom, 'patients': n}
                for nom, n in sorted(compte.items(), key=lambda x: -x[1])]
    elif cle == 'triage_par_medecin':
        compte = {}
        for p in passages:
            if not p.medecin_id:
                continue
            nom = p.medecin.Nom or 'Non renseigné'
            compte[nom] = compte.get(nom, 0) + 1
        return [{'medecin': nom, 'patients': n}
                for nom, n in sorted(compte.items(), key=lambda x: -x[1])]
    elif cle == 'triage_reorientations':
        qs = _scope(historique_Transfert.objects.filter(
            created_at__date=_jour()).select_related(
                'consult', 'consult__patient', 'past_medecin',
                'actuel_medecin'), user)
        return [{
            'patient': (t.consult.patient.nom
                        if t.consult and t.consult.patient else '—'),
            'ancien': t.past_medecin.Nom if t.past_medecin else '—',
            'nouveau': (t.hopital_externe
                        or (t.actuel_medecin.Nom if t.actuel_medecin else '')
                        or '—'),
            'type': t.get_type_mouvement_display(),
            'date': timezone.localtime(t.created_at).strftime('%d/%m/%Y %H:%M'),
        } for t in qs.order_by('-created_at')[:2000]]
    if filtres.get('categorie'):
        passages = [p for p in passages
                    if p.patient
                    and ((p.patient.categorie_malade_id
                          and str(p.patient.categorie_malade_id)
                          == str(filtres['categorie']))
                         or (not p.patient.categorie_malade_id
                             and filtres['categorie'] == 'none'))]
    if filtres.get('service'):
        passages = [p for p in passages
                    if str(p.service_soin_id) == str(filtres['service'])]
    if filtres.get('agent'):
        passages = [p for p in passages
                    if str(p.user_id) == str(filtres['agent'])]
    return [{
        'date': p.date_arrivee.strftime('%d/%m/%Y'),
        'heure': p.heure_arrivee.strftime('%H:%M') if p.heure_arrivee else '—',
        'patient': p.patient.nom if p.patient else '—',
        'categorie': p.patient.categorie_affichage if p.patient else '—',
        'service': p.service_soin.designation if p.service_soin else '—',
        'medecin': p.medecin.Nom if p.medecin else '—',
        'motif': p.motif.designation if p.motif else '—',
        'evaluation': 'Oui' if _a_une_evaluation(p) else 'Non',
    } for p in passages]


# ---------------------------------------------------------------------------
# Prise en charge (poste INFIRMIER)
# ---------------------------------------------------------------------------

def pec_stats(user):
    """Statistiques du service, sur les AFFECTATIONS INFIRMIÈRES réelles.

    « Patient pris en charge » n'est ni un patient enregistré, ni un patient
    orienté vers un médecin, ni une prescription créée : c'est un patient dont
    au moins une prescription porte une infirmière affectée. Le comptage est
    fait sur des PATIENTS DISTINCTS, jamais sur le nombre de prescriptions.
    """
    prescriptions = _prescriptions_jour(user)
    assignees = _prescriptions_infirmiere_jour(user)
    observations = _observations_jour(user)
    from .facturation import filtrer_prescriptions_prete_infirmier
    en_cours = filtrer_prescriptions_prete_infirmier(_scope(PrescriptionMedicale.objects.filter(
        infirmiere__isnull=False,
        consultation__statut='EN_COURS',
        consultation__patient__isnull=False), user))
    eligibles = filtrer_prescriptions_prete_infirmier(
        _scope(PrescriptionMedicale.objects.filter(infirmiere__isnull=False), user))
    termines = _scope(Consultation.objects.filter(
        date_cloture__date=_jour(),
        prescriptions__in=eligibles), user).distinct()
    incomplets = _scope(Consultation.objects.filter(
        statut='EN_COURS',
        prescriptions__in=eligibles,
        consultationetape__statut='EN_ATTENTE'), user).distinct()
    return {
        'profil_stats': 'PEC',
        'pec_patients_jour': assignees.values(
            'consultation__patient_id').distinct().count(),
        'pec_en_cours': en_cours.values(
            'consultation__patient_id').distinct().count(),
        'pec_attente': prescriptions.filter(infirmiere__isnull=True).values(
            'consultation__patient_id').distinct().count(),
        'pec_termines': termines.count(),
        'pec_incomplets': incomplets.count(),
        'pec_prestations_jour': observations.count(),
        'pec_prestations_categorie': observations.values(
            'traitement__traitement').distinct().count(),
        'pec_activite_agent': observations.values(
            'infirmiere_id').distinct().count(),
        'pec_evolution': _scope(Consultation.objects.filter(
            created_at__date__gte=_jour().replace(day=1),
            created_at__date__lte=_jour()), user)
        .values('created_at__date').distinct().count(),
        'pec_evolution_mois': _scope(Consultation.objects.filter(
            created_at__date__gte=_jour().replace(day=1) - timedelta(days=365)),
            user).values('created_at__year', 'created_at__month').distinct().count(),
    }


def pec_lignes(cle, user, filtres):
    if cle == 'pec_patients_jour':
        # AFFECTATION INFIRMIÈRE RÉELLE : une prescription ne compte que si
        # une infirmière lui est affectée. Le patient n'apparaît qu'UNE fois.
        rows, deja = [], set()
        for p in _prescriptions_infirmiere_jour(user).order_by(
                'consultation__patient__nom', 'date_prescription'):
            pid = p.consultation.patient_id
            if not pid or pid in deja:
                continue
            deja.add(pid)
            patient = p.consultation.patient
            rows.append({
                'patient': patient.nom if patient else '—',
                'categorie': patient.categorie_affichage if patient else '—',
                'service': (p.consultation.service_soin.designation
                            if p.consultation.service_soin else '—'),
                'date': timezone.localtime(p.date_prescription).strftime(
                    '%d/%m/%Y %H:%M'),
            })
        return rows
    if cle == 'pec_en_cours':
        from .facturation import filtrer_prescriptions_prete_infirmier
        qs = filtrer_prescriptions_prete_infirmier(_scope(PrescriptionMedicale.objects.filter(
            infirmiere__isnull=False, consultation__statut='EN_COURS',
            consultation__patient__isnull=False).select_related(
                'consultation', 'consultation__patient',
                'consultation__patient__categorie_malade',
                'consultation__service_soin', 'consultation__medecin',
                'infirmiere'), user))
        rows, deja = [], set()
        for p in qs.order_by('consultation__patient__nom'):
            pid = p.consultation.patient_id
            if pid in deja:
                continue
            deja.add(pid)
            c = p.consultation
            rows.append({
                'patient': c.patient.nom if c.patient else '—',
                'categorie': c.patient.categorie_affichage if c.patient else '—',
                'service': c.service_soin.designation if c.service_soin else '—',
                'medecin': c.medecin.Nom if c.medecin else '—',
                'date': timezone.localtime(p.date_prescription).strftime(
                    '%d/%m/%Y %H:%M'),
            })
        return rows
    if cle == 'pec_attente':
        qs = _prescriptions_jour(user).filter(infirmiere__isnull=True)
        rows, deja = [], set()
        for p in qs.order_by('consultation__patient__nom'):
            pid = p.consultation.patient_id
            if not pid or pid in deja:
                continue
            deja.add(pid)
            c = p.consultation
            rows.append({
                'patient': c.patient.nom if c.patient else '—',
                'categorie': c.patient.categorie_affichage if c.patient else '—',
                'arrivee': timezone.localtime(p.date_prescription).strftime(
                    '%d/%m/%Y %H:%M'),
                'motif': (c.service_soin.designation
                          if c.service_soin else 'Prescription sans infirmière'),
            })
        return rows
    if cle == 'pec_termines':
        from .facturation import filtrer_prescriptions_prete_infirmier
        eligibles = filtrer_prescriptions_prete_infirmier(
            _scope(PrescriptionMedicale.objects.filter(infirmiere__isnull=False), user))
        qs = _scope(Consultation.objects.filter(
            date_cloture__date=_jour(), prescriptions__in=eligibles), user).distinct()
        return [{
            'patient': c.patient.nom if c.patient else '—',
            'service': c.service_soin.designation if c.service_soin else '—',
            'cloture': timezone.localtime(c.date_cloture).strftime('%d/%m/%Y %H:%M')
            if c.date_cloture else '—',
            'motif': c.motif_cloture or '—',
        } for c in qs.select_related('patient', 'service_soin')[:2000]]
    if cle == 'pec_incomplets':
        qs = _scope(Consultation.objects.filter(
            statut='EN_COURS',
            prescriptions__infirmiere__isnull=False,
            consultationetape__statut='EN_ATTENTE'), user).distinct()
        return [{
            'patient': c.patient.nom if c.patient else '—',
            'service': c.service_soin.designation if c.service_soin else '—',
            'etapes_restantes': c.consultationetape_set.filter(
                statut='EN_ATTENTE').count(),
            'date': timezone.localtime(c.created_at).strftime('%d/%m/%Y %H:%M'),
        } for c in qs.select_related('patient', 'service_soin')[:2000]]
    if cle == 'pec_prestations_jour':
        qs = _observations_jour(user)
        return [{
            'date': timezone.localtime(o.date_soin).strftime('%d/%m/%Y %H:%M'),
            'patient': (o.traitement.consultation.patient.nom
                        if o.traitement and o.traitement.consultation
                        and o.traitement.consultation.patient else '—'),
            'article': (o.traitement.traitement
                        if o.traitement and o.traitement.traitement else
                        o.soin_effectue or '—'),
            'quantite': 1,
            'sortie': '—',
            'statut': o.get_resultat_display() or '—',
        } for o in qs.order_by('-date_soin')[:2000]]
    if cle == 'pec_evolution':
        debut = _jour().replace(day=1)
        consultations = _scope(Consultation.objects.filter(
            created_at__date__gte=debut, created_at__date__lte=_jour()), user)
        observations = _observations_jour(user)
        jours = {}
        for c in consultations:
            cle_jour = c.created_at.date()
            jours.setdefault(cle_jour, [0, 0])[0] += 1
        for o in observations:
            cle_jour = o.date_soin.date()
            jours.setdefault(cle_jour, [0, 0])[1] += 1
        return [{
            'date': jour.strftime('%d/%m/%Y'),
            'consultations': valeurs[0],
            'prestations': valeurs[1],
        } for jour, valeurs in sorted(jours.items())]
    if cle == 'pec_evolution_mois':
        debut = _jour().replace(day=1) - timedelta(days=365)
        consultations = _scope(Consultation.objects.filter(
            created_at__date__gte=debut), user)
        observations = _observations_jour(user)
        mois = {}
        for c in consultations:
            cle_mois = (c.created_at.year, c.created_at.month)
            mois.setdefault(cle_mois, [0, 0])[0] += 1
        for o in observations:
            cle_mois = (o.date_soin.year, o.date_soin.month)
            mois.setdefault(cle_mois, [0, 0])[1] += 1
        noms = {1: 'Jan', 2: 'Fév', 3: 'Mar', 4: 'Avr', 5: 'Mai', 6: 'Juin',
                7: 'Juil', 8: 'Août', 9: 'Sep', 10: 'Oct', 11: 'Nov', 12: 'Déc'}
        return [{
            'mois': '%s %s' % (noms.get(m, m), annee),
            'consultations': valeurs[0],
            'prestations': valeurs[1],
        } for (annee, m), valeurs in sorted(mois.items())]
    if cle == 'pec_prestations_categorie':
        qs = _observations_jour(user)
        compte = {}
        for o in qs.select_related('traitement'):
            nom = (o.traitement.traitement
                   if o.traitement and o.traitement.traitement
                   else o.soin_effectue or 'Non renseigné')
            entree = compte.setdefault(nom, {'article': nom, 'lignes': 0,
                                             'quantite': 0.0})
            entree['lignes'] += 1
            entree['quantite'] += 1
        return list(compte.values())
    if cle == 'pec_activite_agent':
        qs = _observations_jour(user)
        compte = {}
        for o in qs.select_related('infirmiere'):
            nom = ((o.infirmiere.get_full_name() or o.infirmiere.username)
                   if o.infirmiere else 'Non renseigné')
            entree = compte.setdefault(nom, {'agent': nom, 'lignes': 0,
                                             'quantite': 0.0})
            entree['lignes'] += 1
            entree['quantite'] += 1
        return list(compte.values())
    if cle == 'pec_consommations':
        qs = _scope(ConsommationAccessoire.objects.filter(
            annulee=False).select_related(
                'patient', 'article', 'transfert__service'), user)
        return [{
            'date': timezone.localtime(c.date).strftime('%d/%m/%Y %H:%M'),
            'patient': c.patient.nom if c.patient else '—',
            'produit': c.article.designation if c.article else '—',
            'declaree': c.quantite,
            'en_attente': c.quantite if c.statut == 'EN_ATTENTE' else 0,
            'validee': c.quantite_sortie if c.statut == 'VALIDEE' else 0,
            'statut': c.get_statut_display(),
        } for c in qs.order_by('-date')[:2000]]
    return []


# ---------------------------------------------------------------------------
# Dispatch des listes détaillées
# ---------------------------------------------------------------------------

def lignes(cle, user, filtres=None):
    filtres = filtres or {}
    if cle.startswith('reception_'):
        return reception_lignes(cle, user, filtres)
    if cle.startswith('triage_'):
        return triage_lignes(cle, user, filtres)
    if cle.startswith('pec_'):
        return pec_lignes(cle, user, filtres)
    return []


COLONNES = {
    'reception_patients_jour': (
        ('date', 'Date'), ('patient', 'Patient'), ('dossier', 'Dossier'),
        ('sexe', 'Sexe'), ('telephone', 'Téléphone'),
        ('categorie', 'Catégorie')),
    'reception_historique': (
        ('date', 'Date'), ('patient', 'Patient'), ('dossier', 'Dossier'),
        ('sexe', 'Sexe'), ('telephone', 'Téléphone'),
        ('categorie', 'Catégorie')),
    'reception_consultations_jour': (
        ('date', 'Ouvert le'), ('patient', 'Patient'),
        ('categorie', 'Catégorie'), ('service', 'Service'),
        ('medecin', 'Médecin')),
    'reception_rdv_jour': (
        ('date', 'Date'), ('heure', 'Heure'), ('patient', 'Patient'),
        ('medecin', 'Médecin'), ('statut', 'Statut'), ('motif', 'Motif')),
    'reception_rdv_honores': (
        ('date', 'Date'), ('heure', 'Heure'), ('patient', 'Patient'),
        ('medecin', 'Médecin'), ('statut', 'Statut')),
    'reception_rdv_attente': (
        ('date', 'Date'), ('heure', 'Heure'), ('patient', 'Patient'),
        ('medecin', 'Médecin'), ('statut', 'Statut')),
    'reception_rdv_annules': (
        ('date', 'Date'), ('heure', 'Heure'), ('patient', 'Patient'),
        ('medecin', 'Médecin'), ('statut', 'Statut')),
    'reception_non_orientes': (
        ('date', 'Date'), ('heure', 'Heure'), ('patient', 'Patient'),
        ('categorie', 'Catégorie'), ('motif', 'Motif')),
    'triage_attente': (
        ('date', 'Date'), ('heure', 'Heure'), ('patient', 'Patient'),
        ('categorie', 'Catégorie'), ('motif', 'Motif')),
    'triage_evalues': (
        ('date', 'Date'), ('patient', 'Patient'), ('categorie', 'Catégorie'),
        ('service', 'Service'), ('medecin', 'Médecin'), ('evaluation', 'Évalué')),
    'triage_pris_en_charge': (
        ('date', 'Date'), ('patient', 'Patient'), ('service', 'Service'),
        ('medecin', 'Médecin')),
    'triage_affectes_service': (
        ('date', 'Date'), ('patient', 'Patient'), ('service', 'Service'),
        ('medecin', 'Médecin')),
    'triage_affectes_medecin': (
        ('date', 'Date'), ('patient', 'Patient'), ('medecin', 'Médecin'),
        ('service', 'Service')),
    'triage_evalues_non_orientes': (
        ('date', 'Date'), ('patient', 'Patient'), ('categorie', 'Catégorie'),
        ('motif', 'Motif')),
    'triage_affectations_jour': (
        ('date', 'Date'), ('patient', 'Patient'), ('service', 'Service'),
        ('medecin', 'Médecin')),
    'triage_historique': (
        ('date', 'Date'), ('patient', 'Patient'), ('service', 'Service'),
        ('medecin', 'Médecin'), ('motif', 'Motif')),
    'triage_par_service': (('service', 'Service'),
                           ('patients', 'Patients')),
    'triage_par_medecin': (('medecin', 'Médecin'),
                           ('patients', 'Patients')),
    'triage_reorientations': (
        ('date', 'Date'), ('patient', 'Patient'), ('ancien', 'Ancien'),
        ('nouveau', 'Nouveau'), ('type', 'Type')),
    'pec_patients_jour': (
        ('date', 'Date'), ('patient', 'Patient'), ('categorie', 'Catégorie'),
        ('service', 'Service')),
    'pec_en_cours': (
        ('patient', 'Patient'), ('categorie', 'Catégorie'),
        ('service', 'Service'), ('medecin', 'Médecin'), ('date', 'Ouvert le')),
    'pec_attente': (
        ('arrivee', 'Arrivée'), ('patient', 'Patient'),
        ('categorie', 'Catégorie'), ('motif', 'Motif')),
    'pec_termines': (
        ('patient', 'Patient'), ('service', 'Service'),
        ('cloture', 'Clôturé le'), ('motif', 'Motif')),
    'pec_incomplets': (
        ('patient', 'Patient'), ('service', 'Service'),
        ('etapes_restantes', 'Étapes restantes'), ('date', 'Ouvert le')),
    'pec_prestations_jour': (
        ('date', 'Date'), ('patient', 'Patient'), ('article', 'Produit'),
        ('quantite', 'Déclarée'), ('sortie', 'Sortie'), ('statut', 'Statut')),
    'pec_evolution': (
        ('date', 'Date'), ('consultations', 'Consultations'),
        ('prestations', 'Prestations')),
    'pec_evolution_mois': (
        ('mois', 'Mois'), ('consultations', 'Consultations'),
        ('prestations', 'Prestations')),
    'pec_prestations_categorie': (
        ('article', 'Produit'), ('lignes', 'Lignes'),
        ('quantite', 'Quantité')),
    'pec_activite_agent': (
        ('agent', 'Agent'), ('lignes', 'Lignes'), ('quantite', 'Quantité')),
    'pec_consommations': (
        ('date', 'Date'), ('patient', 'Patient'), ('produit', 'Produit'),
        ('declaree', 'Déclarée'), ('en_attente', 'En attente'),
        ('validee', 'Validée'), ('statut', 'Statut')),
}
