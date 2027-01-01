# -*- coding: utf-8 -*-
from datetime import date, time
"""Couche de facturation centralisée Mediflow (venue → facture → paiements).

Caisse reste le journal des encaissements. Une Facture porte les lignes, les
montants et le reste dû ; aucun montant n'est inventé si aucune règle
tarifaire n'existe.
"""
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from .models import (AffectationPaiement, Caisse, CorrectionFacture, Facture, LigneFacture, Paiement, Passage,
                     ParametreFacturationSociete, PrestationFacturable,
                     PriseEnCharge, RegleTarifaire, ServiceSoin,
                     ExamEffectuez)


def parametre_facturation(passage):
    """Paramètre de facturation de la société de la venue, ou None."""
    societe = getattr(getattr(passage, 'sirccussal', None), 'societe', None)
    if societe is None:
        return None
    qs = ParametreFacturationSociete.objects.filter(societe=societe)
    etab = getattr(passage, 'service_soin', None)
    if etab is not None and getattr(etab, 'code', None):
        spec = qs.filter(etablissement__location=etab.code).first()
        if spec is not None:
            return spec
    return qs.filter(etablissement__isnull=True).first() or qs.first()


def _service_exonere(param, service):
    if param is None or service is None or not param.exoneration_autorisee:
        return False
    return param.services_exoneres.filter(pk=service.pk).exists()


def _service_facturable(param, service, motif=None, date=None, sirccussal=None):
    if service is not None and not getattr(service, 'facturable', True):
        return False
    if param is None:
        return True
    if not param.services_factures.exists():
        return True
    if service is None or param.services_factures.filter(pk=service.pk).exists():
        return True
    # Une règle tarifaire FACTURABLE explicitement configurée pour le service
    # rend la venue facturable même si le service n'a pas été coché dans le
    # paramètre général de la société (règle métier de la tâche 208).
    if service is not None:
        date = date or timezone.localdate()
        regles = RegleTarifaire.objects.filter(
            actif=True, type_regle='FACTURABLE', service=service).filter(
            Q(date_debut__isnull=True) | Q(date_debut__lte=date)).filter(
            Q(date_fin__isnull=True) | Q(date_fin__gte=date))
        if sirccussal is not None:
            regles = regles.filter(Q(sirccussal=sirccussal) | Q(sirccussal__isnull=True))
        if motif is not None:
            regles = regles.filter(Q(motif=motif) | Q(motif__isnull=True))
        if regles.exists():
            return True
    return False


def trouver_regle_tarifaire(service, motif, date=None, sirccussal=None,
                            type_traitement=None):
    date = date or timezone.localdate()
    qs = RegleTarifaire.objects.filter(actif=True).filter(
        Q(date_debut__isnull=True) | Q(date_debut__lte=date)).filter(
        Q(date_fin__isnull=True) | Q(date_fin__gte=date))
    if sirccussal is not None:
        qs = qs.filter(Q(sirccussal=sirccussal) | Q(sirccussal__isnull=True))
    if service is not None:
        qs = qs.filter(Q(service=service) | Q(service__isnull=True))
    else:
        qs = qs.filter(service__isnull=True)
    if motif is not None:
        qs = qs.filter(Q(motif=motif) | Q(motif__isnull=True))
    else:
        qs = qs.filter(motif__isnull=True)
    if type_traitement is not None:
        qs = qs.filter(Q(type_traitement=type_traitement)
                       | Q(type_traitement__isnull=True))
    else:
        qs = qs.filter(type_traitement__isnull=True)
    return sorted(qs, key=lambda r: (
        0 if r.type_traitement_id else 1,
        0 if r.motif_id else 1, 0 if r.service_id else 1, r.id))[0] if qs else None


def creer_facture_venue(passage, user=None, lignes_extra=None, etape='RECEPTION'):
    """Crée (ou retourne) la facture d'une venue selon la règle applicable."""
    if passage is None:
        return None
    existante = (passage.factures.exclude(statut='ANNULEE')
                 .order_by('-created_at', '-id').first())
    if existante is not None:
        return existante
    service = passage.service_destination or passage.service_soin
    motif = passage.motif
    param = parametre_facturation(passage)
    if ((param is not None and not param.facturation_active)
            or not _service_facturable(param, service, motif=motif,
                                           date=passage.date_arrivee,
                                           sirccussal=passage.sirccussal)):
        # Service / type non facturable : aucune ligne à encaisser. S'il existe
        # une orientation (médecin, infirmière ou service de destination), le
        # patient passe directement au service suivant ; sinon la venue reste
        # dans le dossier sans entrer dans la file de facturation.
        oriente = bool(passage.medecin_id or passage.infirmiere_id
                       or (passage.service_destination_id
                           and passage.service_soin_id
                           and passage.service_destination_id != passage.service_soin_id))
        passage.statut_venue = 'EN_SERVICE' if oriente else 'AUTORISEE'
        champs = ['statut_venue', 'updated_at']
        if oriente and getattr(passage, 'type_venue', 'CONSULTATION') == 'CONSULTATION':
            passage.triage_confirme = True
            passage.date_triage = timezone.now()
            champs += ['triage_confirme', 'date_triage']
        passage.save(update_fields=champs)
        return None
    if (param is not None and etape == 'RECEPTION'
            and getattr(param, 'moment_facturation', 'AVANT_TRIAGE') != 'AVANT_TRIAGE'):
        passage.statut_venue = 'ARRIVEE'
        passage.save(update_fields=['statut_venue', 'updated_at'])
        return None
    exonere = _service_exonere(param, service)
    regle = trouver_regle_tarifaire(service, motif, passage.date_arrivee,
                                    passage.sirccussal)
    with transaction.atomic():
        facture = Facture.objects.create(
            patient=passage.patient,
            passage=passage,
            consultation=passage.consultation,
            service=service,
            motif=motif,
            statut='BROUILLON',
            devise=(regle.devise if regle else 'USD'),
            user=user or passage.user,
            sirccussal=passage.sirccussal,
        )
        lignes = list(lignes_extra or [])
        if not lignes:
            designation = (regle.libelle if regle and regle.libelle else
                           ((motif.designation if motif else '') or
                            (service.designation if service else 'Prestation')))
            type_regle = 'GRATUITE' if exonere else (regle.type_regle if regle else 'FACTURABLE')
            usd = 0.0 if exonere or type_regle in ('GRATUITE', 'INCLUSE') else (float(regle.montant_usd or 0) if regle else 0.0)
            cdf = 0.0 if exonere or type_regle in ('GRATUITE', 'INCLUSE') else (float(regle.montant_cdf or 0) if regle else 0.0)
            if regle and regle.devise == 'FC':
                # Une règle en FC peut ne porter que le montant CDF.
                pass
            lignes.append({
                'designation': designation,
                'quantite': 1,
                'prix_unitaire_usd': usd,
                'prix_unitaire_cdf': cdf,
                'montant_usd': usd,
                'montant_cdf': cdf,
                'type_regle': type_regle,
                'incluse': type_regle == 'INCLUSE',
                'gratuite': type_regle == 'GRATUITE',
                'regle': regle,
            })
        for ligne in lignes:
            LigneFacture.objects.create(
                facture=facture,
                regle=ligne.get('regle'),
                designation=(ligne.get('designation') or 'Prestation')[:180],
                quantite=float(ligne.get('quantite', 1)),
                prix_unitaire_usd=float(ligne.get('prix_unitaire_usd', 0)),
                prix_unitaire_cdf=float(ligne.get('prix_unitaire_cdf', 0)),
                montant_usd=float(ligne.get('montant_usd', 0)),
                montant_cdf=float(ligne.get('montant_cdf', 0)),
                type_regle=ligne.get('type_regle', 'FACTURABLE'),
                incluse=bool(ligne.get('incluse')),
                gratuite=bool(ligne.get('gratuite')),
            )
        totaux = facture.lignes.aggregate(usd=Sum('montant_usd'),
                                          cdf=Sum('montant_cdf'))
        facture.total_usd = float(totaux['usd'] or 0)
        facture.total_cdf = float(totaux['cdf'] or 0)
        facture.reste_usd = facture.total_usd
        facture.reste_cdf = facture.total_cdf
        if facture.total_usd > 0 or facture.total_cdf > 0:
            facture.statut = 'EN_ATTENTE_CAISSE'
            passage.statut_venue = 'EN_ATTENTE_CAISSE'
        else:
            facture.statut = 'AUTORISEE'
            passage.statut_venue = 'AUTORISEE'
        facture.reference = facture.reference or ('FACT-%s-%s' % (
            timezone.localdate().strftime('%Y'), facture.id))
        facture.save()
        passage.save(update_fields=['statut_venue', 'updated_at'])
    return facture




def ligne_est_soldee(ligne):
    """Une ligne est soldée si son montant USD ou CDF est intégralement couvert
    par des affectations de paiements confirmés (ou si son montant est nul)."""
    if ligne is None:
        return True
    montant_usd = float(ligne.montant_usd or 0)
    montant_cdf = float(ligne.montant_cdf or 0)
    if montant_usd <= 0.001 and montant_cdf <= 0.001:
        return True
    agg = ligne.affectations_paiement.filter(
        paiement__statut='CONFIRME').aggregate(usd=Sum('montant_usd'), cdf=Sum('montant_cdf'))
    paye_usd = float(agg['usd'] or 0)
    paye_cdf = float(agg['cdf'] or 0)
    if montant_usd > 0.001:
        return paye_usd >= montant_usd - 0.001
    return paye_cdf >= montant_cdf - 0.001


def _allouer_paiement(facture, paiement):
    """Alloue un paiement confirmé aux lignes de la facture, dans l'ordre.

    L'allocation est idempotente : si des affectations existent déjà pour ce
    paiement, rien n'est recréé.
    """
    if paiement is None or paiement.statut != 'CONFIRME':
        return []
    if AffectationPaiement.objects.filter(paiement=paiement).exists():
        return list(AffectationPaiement.objects.filter(paiement=paiement))
    reste_usd = float(paiement.montant_usd or 0)
    reste_cdf = float(paiement.montant_cdf or 0)
    creees = []
    for ligne in facture.lignes.all().order_by('id'):
        if reste_usd <= 0.001 and reste_cdf <= 0.001:
            break
        m_usd = float(ligne.montant_usd or 0)
        m_cdf = float(ligne.montant_cdf or 0)
        if m_usd <= 0.001 and m_cdf <= 0.001:
            continue
        deja = ligne.affectations_paiement.filter(
            paiement__statut='CONFIRME').aggregate(usd=Sum('montant_usd'), cdf=Sum('montant_cdf'))
        du_usd = max(0.0, m_usd - float(deja['usd'] or 0)) if m_usd > 0.001 else 0.0
        du_cdf = max(0.0, m_cdf - float(deja['cdf'] or 0)) if m_cdf > 0.001 else 0.0
        alloc_usd = min(reste_usd, du_usd) if du_usd > 0.001 else 0.0
        alloc_cdf = min(reste_cdf, du_cdf) if du_cdf > 0.001 else 0.0
        if alloc_usd > 0.001 or alloc_cdf > 0.001:
            creees.append(AffectationPaiement.objects.create(
                paiement=paiement, facture=facture, ligne=ligne,
                montant_usd=round(alloc_usd, 2), montant_cdf=round(alloc_cdf, 2)))
            reste_usd -= alloc_usd
            reste_cdf -= alloc_cdf
    return creees


def _appliquer_paiement(facture, paiement, user=None):
    facture.reste_usd = max(0.0, facture.reste_usd - float(paiement.montant_usd or 0))
    facture.reste_cdf = max(0.0, facture.reste_cdf - float(paiement.montant_cdf or 0))
    # Les montants USD et CDF d'une même ligne sont deux expressions du même
    # tarif : lorsque l'une des deux devises est soldée, l'autre n'est pas
    # exigée une seconde fois.
    if facture.reste_usd <= 0.001 and (paiement.montant_usd or 0) > 0:
        facture.reste_cdf = 0.0
    if facture.reste_cdf <= 0.001 and (paiement.montant_cdf or 0) > 0:
        facture.reste_usd = 0.0
    facture.statut = ('PAYEE' if facture.reste_usd <= 0.001
                      and facture.reste_cdf <= 0.001
                      else 'PARTIELLEMENT_PAYEE')
    facture.save(update_fields=['reste_usd', 'reste_cdf', 'statut', 'updated_at'])
    # Affectation explicite du paiement aux lignes, puis libération des
    # prestations dont la ligne est réellement soldée.
    _allouer_paiement(facture, paiement)
    for prestation in facture.prestations.all():
        if getattr(prestation, 'incluse_forfait', False):
            prestation.statut = 'AUTORISEE'
            prestation.save(update_fields=['statut', 'updated_at'])
            continue
        ligne = prestation.ligne_facture
        if ligne is not None and ligne_est_soldee(ligne):
            if prestation.statut != 'PAYEE':
                prestation.statut = 'PAYEE'
                prestation.save(update_fields=['statut', 'updated_at'])
            if prestation.examen_effectue_id:
                ExamEffectuez.objects.filter(pk=prestation.examen_effectue_id).update(
                    financier_autorise=True)
        elif facture.statut == 'PAYEE':
            # Facture entièrement soldée : toutes les lignes le sont, y compris
            # les anciennes prestations sans ligne détaillée.
            prestation.statut = 'PAYEE'
            prestation.save(update_fields=['statut', 'updated_at'])
            if prestation.examen_effectue_id:
                ExamEffectuez.objects.filter(pk=prestation.examen_effectue_id).update(
                    financier_autorise=True)
    if facture.passage_id:
        passage = facture.passage
        if facture.statut == 'PAYEE':
            # TRANSMISSION AUTOMATIQUE APRÈS PAIEMENT CONFIRMÉ : si un médecin
            # ou une infirmière était préparé sur la venue/consultation, le
            # patient passe immédiatement dans le service concerné. Sinon la
            # venue reste à orienter par la facturation.
            consult = getattr(passage, 'consultation', None)
            if consult is not None:
                champs_consult = []
                if passage.medecin_id and not consult.medecin_id:
                    consult.medecin = passage.medecin
                    champs_consult.append('medecin')
                if passage.infirmiere_id and not consult.infirmiere_id:
                    consult.infirmiere = passage.infirmiere
                    champs_consult.append('infirmiere')
                if champs_consult:
                    champs_consult.append('updated_at')
                    consult.save(update_fields=champs_consult)
            if passage.medecin_id or passage.infirmiere_id or (
                    consult is not None and (consult.medecin_id or consult.infirmiere_id)):
                passage.statut_venue = 'EN_SERVICE'
            else:
                passage.statut_venue = 'A_ORIENTER'
        elif passage.statut_venue == 'ARRIVEE':
            passage.statut_venue = 'EN_ATTENTE_CAISSE'
        passage.save(update_fields=['statut_venue', 'updated_at'])


def enregistrer_paiement(facture, montant_usd=0, montant_cdf=0, user=None,
                         mode='ESPECES', observation='', creer_caisse=True,
                         confirmer=True):
    montant_usd = float(montant_usd or 0)
    montant_cdf = float(montant_cdf or 0)
    if facture is None or facture.statut == 'ANNULEE':
        raise ValueError("Facture introuvable ou annulée.")
    if montant_usd < 0 or montant_cdf < 0 or (montant_usd == 0 and montant_cdf == 0):
        raise ValueError("Le montant du paiement doit être strictement positif.")
    param = parametre_facturation(facture.passage) if facture.passage_id else None
    with transaction.atomic():
        facture = Facture.objects.select_for_update().get(pk=facture.pk)
        if montant_usd > facture.reste_usd + 0.001 or montant_cdf > facture.reste_cdf + 0.001:
            raise ValueError("Le paiement dépasse le reste dû de la facture.")
        if param is not None and not param.paiement_partiel_autorise and not confirmer:
            raise ValueError("Le paiement partiel n'est pas autorisé pour cette société.")
        if param is not None and not param.paiement_partiel_autorise:
            if (montant_usd < facture.reste_usd - 0.001
                    or montant_cdf < facture.reste_cdf - 0.001):
                raise ValueError("Le paiement partiel n'est pas autorisé pour cette société.")
        paiement = Paiement.objects.create(
            facture=facture,
            montant_usd=montant_usd,
            montant_cdf=montant_cdf,
            mode=mode,
            statut=('CONFIRME' if confirmer else 'EN_ATTENTE'),
            confirme_par=user if confirmer else None,
            date_confirmation=timezone.now() if confirmer else None,
            caissier=user,
            observation=(observation or '')[:250] or None,
            user=user,
            sirccussal=facture.sirccussal,
        )
        if confirmer:
            caisse = None
            if creer_caisse:
                caisse = Caisse.objects.create(
                    type_operation='ENTREE',
                    patient=facture.patient,
                    libelle_consultation='Paiement facture %s' % (facture.reference or facture.id),
                    montant_dollars=montant_usd,
                    montant_francs=montant_cdf,
                    taux_jour=1,
                    user=user,
                    sirccussal=facture.sirccussal,
                )
            paiement.caisse = caisse
            paiement.save(update_fields=['caisse'])
            _appliquer_paiement(facture, paiement, user)
    return paiement


def valider_paiement(paiement, user=None):
    """Confirme un paiement enregistré en attente et met à jour la facture."""
    if paiement is None or paiement.statut != 'EN_ATTENTE':
        raise ValueError("Paiement introuvable ou déjà traité.")
    with transaction.atomic():
        paiement = Paiement.objects.select_for_update().get(pk=paiement.pk)
        facture = Facture.objects.select_for_update().get(pk=paiement.facture_id)
        if facture.statut == 'ANNULEE':
            raise ValueError("Facture annulée.")
        paiement.statut = 'CONFIRME'
        paiement.confirme_par = user
        paiement.date_confirmation = timezone.now()
        if paiement.caisse_id is None:
            paiement.caisse = Caisse.objects.create(
                type_operation='ENTREE', patient=facture.patient,
                libelle_consultation='Paiement facture %s' % (facture.reference or facture.id),
                montant_dollars=paiement.montant_usd,
                montant_francs=paiement.montant_cdf, taux_jour=1,
                user=user, sirccussal=facture.sirccussal)
        paiement.save(update_fields=['statut', 'confirme_par',
                                     'date_confirmation', 'caisse'])
        _appliquer_paiement(facture, paiement, user)
    return paiement


def annuler_facture(facture, user=None, motif=''):
    if facture is None:
        raise ValueError("Facture introuvable.")
    with transaction.atomic():
        facture = Facture.objects.select_for_update().get(pk=facture.pk)
        if facture.statut == 'PAYEE':
            raise ValueError("Une facture déjà soldée ne peut pas être annulée.")
        facture.statut = 'ANNULEE'
        facture.observation = ((facture.observation or '') + ' | Annulée: ' + (motif or '')).strip()[:250]
        facture.save(update_fields=['statut', 'observation', 'updated_at'])
        if facture.passage_id:
            facture.passage.statut_venue = 'ANNULEE'
            facture.passage.save(update_fields=['statut_venue', 'updated_at'])
    return facture


def orienter_passage(passage, service, user=None):
    if passage is None:
        raise ValueError("Venue introuvable.")
    with transaction.atomic():
        passage = Passage.objects.select_for_update().get(pk=passage.pk)
        passage.service_destination = service
        passage.statut_venue = 'EN_SERVICE'
        passage.save(update_fields=['service_destination', 'statut_venue', 'updated_at'])
    return passage


def ajouter_prise_en_charge(facture, tiers, montant_usd=0, montant_cdf=0,
                             date_debut=None, date_fin=None, user=None,
                             observation=''):
    if facture is None:
        raise ValueError("Facture requise.")
    tiers = (tiers or '').strip()
    if not tiers:
        raise ValueError("Le tiers payeur est obligatoire.")
    p = PriseEnCharge.objects.create(
        facture=facture,
        passage=facture.passage,
        patient=facture.patient,
        tiers=tiers[:150],
        montant_couvert_usd=float(montant_usd or 0),
        montant_couvert_cdf=float(montant_cdf or 0),
        reste_patient_usd=max(0.0, float(facture.reste_usd) - float(montant_usd or 0)),
        reste_patient_cdf=max(0.0, float(facture.reste_cdf) - float(montant_cdf or 0)),
        date_debut=date_debut,
        date_fin=date_fin,
        auteur=user,
        observation=(observation or '')[:250] or None,
        user=user,
        sirccussal=facture.sirccussal,
    )
    return p

def corriger_facture(facture, lignes, user=None, motif=''):
    """Corrige les lignes d'une facture non soldée et conserve l'historique."""
    if facture is None:
        raise ValueError("Facture introuvable.")
    with transaction.atomic():
        facture = Facture.objects.select_for_update().get(pk=facture.pk)
        if facture.statut == 'ANNULEE':
            raise ValueError("Une facture annulée ne peut pas être corrigée.")
        if facture.statut == 'PAYEE':
            raise ValueError("Une facture déjà soldée ne peut pas être corrigée.")
        if not lignes:
            raise ValueError("La facture doit contenir au moins une ligne.")
        ancien = {
            'total_usd': facture.total_usd, 'total_cdf': facture.total_cdf,
            'reste_usd': facture.reste_usd, 'reste_cdf': facture.reste_cdf,
            'statut': facture.statut,
            'lignes': list(facture.lignes.values(
                'designation', 'quantite', 'prix_unitaire_usd',
                'prix_unitaire_cdf', 'montant_usd', 'montant_cdf',
                'type_regle', 'incluse', 'gratuite')),
        }
        facture.lignes.all().delete()
        for ligne in lignes:
            quantite = float(ligne.get('quantite') or 1)
            if quantite <= 0:
                raise ValueError("La quantité doit être strictement positive.")
            designation = (ligne.get('designation') or '').strip()[:180]
            if not designation:
                raise ValueError("La désignation de chaque ligne est obligatoire.")
            usd = float(ligne.get('montant_usd') or 0)
            cdf = float(ligne.get('montant_cdf') or 0)
            if usd < 0 or cdf < 0:
                raise ValueError("Les montants ne peuvent pas être négatifs.")
            type_regle = ligne.get('type_regle') or 'FACTURABLE'
            if type_regle not in ('FACTURABLE', 'INCLUSE', 'GRATUITE',
                                   'PRISE_EN_CHARGE', 'CREDIT', 'PAIEMENT_DIFFERE'):
                type_regle = 'FACTURABLE'
            LigneFacture.objects.create(
                facture=facture,
                designation=designation,
                quantite=quantite,
                prix_unitaire_usd=float(ligne.get('prix_unitaire_usd') or usd),
                prix_unitaire_cdf=float(ligne.get('prix_unitaire_cdf') or cdf),
                montant_usd=usd,
                montant_cdf=cdf,
                type_regle=type_regle,
                incluse=(type_regle == 'INCLUSE'),
                gratuite=(type_regle == 'GRATUITE'),
            )
        facture.total_usd = float(facture.lignes.aggregate(t=Sum('montant_usd'))['t'] or 0)
        facture.total_cdf = float(facture.lignes.aggregate(t=Sum('montant_cdf'))['t'] or 0)
        paye_usd = float(facture.paiements.filter(statut='CONFIRME').aggregate(t=Sum('montant_usd'))['t'] or 0)
        paye_cdf = float(facture.paiements.filter(statut='CONFIRME').aggregate(t=Sum('montant_cdf'))['t'] or 0)
        facture.reste_usd = max(0.0, facture.total_usd - paye_usd)
        facture.reste_cdf = max(0.0, facture.total_cdf - paye_cdf)
        if facture.total_usd <= 0.001 and facture.total_cdf <= 0.001:
            facture.statut = 'AUTORISEE'
        elif facture.reste_usd <= 0.001 and facture.reste_cdf <= 0.001:
            facture.statut = 'PAYEE'
        elif paye_usd > 0 or paye_cdf > 0:
            facture.statut = 'PARTIELLEMENT_PAYEE'
        else:
            facture.statut = 'EN_ATTENTE_CAISSE'
        facture.observation = ((facture.observation or '') + ' | Correction: ' + (motif or '')).strip()[:250]
        facture.save()
        CorrectionFacture.objects.create(
            facture=facture, motif=(motif or '')[:250] or None,
            ancienne_valeur=ancien,
            nouvelle_valeur={
                'total_usd': facture.total_usd, 'total_cdf': facture.total_cdf,
                'reste_usd': facture.reste_usd, 'reste_cdf': facture.reste_cdf,
                'statut': facture.statut,
                'lignes': list(facture.lignes.values(
                    'designation', 'quantite', 'montant_usd', 'montant_cdf',
                    'type_regle')),
            },
            auteur=user, user=user, sirccussal=facture.sirccussal)
        if facture.passage_id:
            passage = facture.passage
            if facture.statut == 'PAYEE':
                passage.statut_venue = 'A_ORIENTER'
            elif facture.statut == 'EN_ATTENTE_CAISSE':
                passage.statut_venue = 'EN_ATTENTE_CAISSE'
            passage.save(update_fields=['statut_venue', 'updated_at'])
    return facture

def creer_prestation_examen(examen_effectue, user=None):
    """Crée la prestation financière d'un examen sans modifier la demande."""
    if examen_effectue is None:
        return None
    source_id = str(examen_effectue.pk)
    if PrestationFacturable.objects.filter(source_type='EXAMEN',
                                           source_id=source_id).exists():
        return PrestationFacturable.objects.get(source_type='EXAMEN',
                                                source_id=source_id)
    examen = examen_effectue.examen
    famille = ''
    if examen is not None:
        if getattr(examen, 'type', None) and getattr(examen.type, 'famille', None):
            famille = examen.type.famille
        else:
            famille = getattr(examen, 'famille', '') or ''
    code_service = 'LABORATOIRE' if famille == 'LABORATOIRE' else 'IMAGERIE'
    service = ServiceSoin.objects.filter(code=code_service).first()
    passage = (examen_effectue.passage or
               (examen_effectue.consultation.dernier_passage
                if examen_effectue.consultation else None))
    patient = examen_effectue.patient or (passage.patient if passage else None)
    montant_usd = float(examen_effectue.prix_applique or 0)
    if montant_usd <= 0 and examen is not None:
        montant_usd = float(examen.prix or 0)
    montant_cdf = 0.0
    if examen is not None and (getattr(examen, 'devise', 'USD') or 'USD') in ('FC', 'CDF'):
        montant_cdf = montant_usd
        montant_usd = 0.0
    param = parametre_facturation(passage) if passage else None
    avant = getattr(param, 'examen_avant_paiement', True) if param else True
    statut = 'EN_ATTENTE_PAIEMENT' if (avant and (montant_usd > 0 or montant_cdf > 0)) else 'AUTORISEE'
    prestation = PrestationFacturable.objects.create(
        source_type='EXAMEN', source_id=source_id,
        patient=patient, passage=passage,
        consultation=examen_effectue.consultation,
        examen_effectue=examen_effectue,
        service_origine=(examen_effectue.consultation.service_soin
                         if examen_effectue.consultation else None),
        service_destination=service,
        prescripteur=examen_effectue.user and getattr(examen_effectue.user, 'medecin_set', None) and examen_effectue.user.medecin_set.first() or None,
        designation=(examen.examen if examen else 'Examen'),
        quantite=1, prix_unitaire_usd=montant_usd, prix_unitaire_cdf=montant_cdf,
        montant_usd=montant_usd, montant_cdf=montant_cdf, statut=statut,
        date_prestation=examen_effectue.created_at or timezone.now(),
        user=user or examen_effectue.user,
        sirccussal=examen_effectue.sirccussal,
    )
    examen_effectue.financier_autorise = (statut == 'AUTORISEE')
    examen_effectue.save(update_fields=['financier_autorise', 'updated_at'])
    return prestation


def creer_prestation_consommation(conso, user=None):
    """Prestation d'une consommation réellement déclarée pour un patient/consultation.

    Une consommation rattachée uniquement à la société, la succursale, un
    service ou une salle (sans patient ni consultation) n'entre jamais dans la
    facturation.
    """
    if conso is None or getattr(conso, 'annulee', False):
        return None
    if not getattr(conso, 'facturable', True):
        return None
    source_id = str(conso.pk)
    existante = PrestationFacturable.objects.filter(
        source_type='CONSOMMATION', source_id=source_id).first()
    if existante is not None:
        return existante
    patient = conso.patient
    passage = getattr(conso, 'passage', None)
    consultation = getattr(conso, 'consultation', None)
    if patient is None and passage is not None:
        patient = getattr(passage, 'patient', None)
    if patient is None and consultation is not None:
        patient = getattr(consultation, 'patient', None)
    if consultation is None and passage is not None:
        consultation = getattr(passage, 'consultation', None)
    if patient is None and consultation is None:
        return None
    article = conso.article
    # Prix de VENTE réellement configuré en Pharmacie, avec la même règle que
    # la facturation pharmacie : le prix CDF permet de déduire l'USD via le
    # taux applicable quand seul le CDF est renseigné (et inversement).
    usd = float(getattr(article, 'prix_vente', 0) or 0) if article else 0.0
    cdf = float(getattr(article, 'prix_vente_cdf', 0) or 0) if article else 0.0
    taux = 0.0
    try:
        from .taux_change import taux_change_contexte
        info_taux = taux_change_contexte(
            user=user or conso.user, succursale=conso.sirccussal)
        if info_taux.get('disponible'):
            taux = float(info_taux.get('taux') or 0)
    except Exception:
        taux = 0.0
    if usd <= 0 and cdf > 0 and taux > 0:
        usd = cdf / taux
    if cdf <= 0 and usd > 0 and taux > 0:
        cdf = usd * taux
    qte = float(conso.quantite_sortie or conso.quantite or 0)
    return PrestationFacturable.objects.create(
        source_type='CONSOMMATION', source_id=source_id,
        patient=patient, passage=passage,
        consultation=consultation,
        service_origine=(
        (consultation.service_soin if consultation is not None else None)
        or (passage.service_soin if passage is not None else None)),
        designation=(article.designation if article else 'Produit consommé'),
        quantite=qte, prix_unitaire_usd=usd, prix_unitaire_cdf=cdf,
        montant_usd=usd * qte, montant_cdf=cdf * qte,
        statut='A_FACTURER', date_prestation=conso.date or timezone.now(),
        user=user or conso.user, sirccussal=conso.sirccussal,
        observation='Consommation déclarée en prise en charge')


def _type_traitement_est_externe(type_traitement):
    if type_traitement is None:
        return False
    texte = ((type_traitement.code or '') + ' ' + (type_traitement.designation or '')).lower()
    return 'externe' in texte


def creer_prestation_soin(prescription, user=None):
    """Facture la PRESCRIPTION ENTIÈRE comme unité de soin (jamais ses lignes)."""
    if prescription is None:
        return None
    source_id = str(prescription.pk)
    existante = PrestationFacturable.objects.filter(
        source_type='SOIN', source_id=source_id).first()
    if existante is not None:
        return existante
    if not prescription.infirmiere_id:
        return None
    type_traitement = getattr(prescription, 'type_traitement', None)
    if _type_traitement_est_externe(type_traitement):
        return None
    if type_traitement is not None and not getattr(type_traitement, 'facturable', True):
        return None
    consultation = prescription.consultation
    passage = prescription.passage or (
        consultation.dernier_passage if consultation is not None else None)
    service = (consultation.service_soin if consultation is not None else None)
    if service is None and passage is not None:
        service = passage.service_soin
    param = parametre_facturation(passage) if passage is not None else None
    if not _service_facturable(param, service):
        return None
    regle = trouver_regle_tarifaire(
        service, None, prescription.date_prescription.date()
        if getattr(prescription, 'date_prescription', None) else None,
        prescription.sirccussal, type_traitement=type_traitement)
    type_regle = regle.type_regle if regle else 'FACTURABLE'
    usd = 0.0 if type_regle in ('GRATUITE', 'INCLUSE') else (
        float(regle.montant_usd or 0) if regle else 0.0)
    cdf = 0.0 if type_regle in ('GRATUITE', 'INCLUSE') else (
        float(regle.montant_cdf or 0) if regle else 0.0)
    patient = (consultation.patient if consultation is not None else None) or (
        passage.patient if passage is not None else None)
    if patient is None:
        return None
    libelle_type = ((type_traitement.designation or type_traitement.code)
                    if type_traitement is not None else 'Soin')
    infirmiere = prescription.infirmiere
    nom_inf = ''
    if infirmiere is not None:
        nom_inf = ((infirmiere.get_full_name() or '').strip()
                   or infirmiere.username or '')
    return PrestationFacturable.objects.create(
        source_type='SOIN', source_id=source_id,
        patient=patient, passage=passage, consultation=consultation,
        service_origine=(consultation.service_soin if consultation is not None else None),
        service_destination=service,
        prescripteur=prescription.medecin,
        designation=('Soin %s — prescription #%s%s' % (
            libelle_type, prescription.pk,
            (' — infirmier : ' + nom_inf) if nom_inf else ''))[:180],
        quantite=1, prix_unitaire_usd=usd, prix_unitaire_cdf=cdf,
        montant_usd=usd, montant_cdf=cdf,
        statut=('AUTORISEE' if type_regle in ('GRATUITE', 'INCLUSE') else 'A_FACTURER'),
        date_prestation=(prescription.date_prescription or timezone.now()),
        user=user or prescription.user,
        sirccussal=(prescription.sirccussal or getattr(consultation, 'sirccussal', None)),
        observation=('Prescription entière #%s — type : %s' % (
            prescription.pk, libelle_type))[:250])


def valider_sans_encaisser(facture, user=None, observation=''):
    """Validation sans encaissement : aucune Caisse ni Paiement n'est créé."""
    if facture is None:
        raise ValueError("Facture requise.")
    with transaction.atomic():
        facture = Facture.objects.select_for_update().get(pk=facture.pk)
        if facture.statut == 'ANNULEE':
            raise ValueError("Facture annulée.")
        if facture.statut == 'AUTORISEE':
            return facture
        if facture.statut == 'PAYEE':
            return facture
        facture.statut = 'AUTORISEE'
        facture.observation = ((facture.observation or '')
                               + ' | Validation sans encaissement'
                               + (': ' + observation if observation else '')).strip()[:250]
        facture.save(update_fields=['statut', 'observation', 'updated_at'])
        for prestation in facture.prestations.all():
            prestation.statut = 'AUTORISEE'
            prestation.save(update_fields=['statut', 'updated_at'])
            if prestation.examen_effectue_id:
                ExamEffectuez.objects.filter(pk=prestation.examen_effectue_id).update(
                    financier_autorise=True)
        if facture.passage_id:
            passage = facture.passage
            passage.statut_venue = ('EN_SERVICE'
                                    if (passage.medecin_id or passage.infirmiere_id)
                                    else 'A_ORIENTER')
            passage.save(update_fields=['statut_venue', 'updated_at'])
    return facture


def facturer_prestation(prestation, user=None, facture_cible=None):
    """Ajoute une prestation à la facture ouverte de sa venue (ou en crée une)."""
    if prestation is None:
        raise ValueError("Prestation introuvable.")
    with transaction.atomic():
        prestation = PrestationFacturable.objects.select_for_update().get(pk=prestation.pk)
        if getattr(prestation, 'incluse_forfait', False):
            raise ValueError("Cette consommation est déjà incluse dans un forfait : elle ne peut pas être facturée séparément.")
        if prestation.facture_id:
            return prestation.facture
        facture = facture_cible
        if facture is not None and facture.statut == 'PAYEE':
            raise ValueError("Cette facture est déjà payée : elle ne peut plus être modifiée.")
        if facture is None and prestation.passage_id:
            facture = (prestation.passage.factures
                       .exclude(statut__in=('ANNULEE', 'PAYEE'))
                       .order_by('-created_at', '-id').first())
        if facture is None and prestation.consultation_id:
            facture = (Facture.objects.filter(
                Q(consultation_id=prestation.consultation_id)
                | Q(passage__consultation_id=prestation.consultation_id))
                .exclude(statut__in=('ANNULEE', 'PAYEE'))
                .order_by('-created_at', '-id').first())
        if facture is None:
            facture = Facture.objects.create(
                patient=prestation.patient, passage=prestation.passage,
                consultation=prestation.consultation,
                service=prestation.service_destination,
                statut='BROUILLON', devise='USD', total_usd=0, total_cdf=0,
                reste_usd=0, reste_cdf=0, user=user, sirccussal=prestation.sirccussal)
            facture.reference = 'FACT-%s-%s' % (timezone.localdate().strftime('%Y'), facture.id)
        ligne = LigneFacture.objects.create(
            facture=facture, designation=prestation.designation[:180],
            quantite=prestation.quantite or 1,
            prix_unitaire_usd=prestation.prix_unitaire_usd,
            prix_unitaire_cdf=prestation.prix_unitaire_cdf,
            montant_usd=prestation.montant_usd,
            montant_cdf=prestation.montant_cdf,
            type_regle='FACTURABLE')
        prestation.facture = facture
        prestation.ligne_facture = ligne
        prestation.statut = ('EN_ATTENTE_PAIEMENT'
                             if (prestation.montant_usd > 0 or prestation.montant_cdf > 0)
                             else 'AUTORISEE')
        prestation.save(update_fields=['facture', 'ligne_facture', 'statut', 'updated_at'])
        totaux = facture.lignes.aggregate(usd=Sum('montant_usd'), cdf=Sum('montant_cdf'))
        paye = facture.paiements.filter(statut='CONFIRME').aggregate(
            usd=Sum('montant_usd'), cdf=Sum('montant_cdf'))
        facture.total_usd = float(totaux['usd'] or 0)
        facture.total_cdf = float(totaux['cdf'] or 0)
        facture.reste_usd = max(0.0, facture.total_usd - float(paye['usd'] or 0))
        facture.reste_cdf = max(0.0, facture.total_cdf - float(paye['cdf'] or 0))
        facture.statut = 'EN_ATTENTE_CAISSE' if (facture.reste_usd > 0.001 or facture.reste_cdf > 0.001) else 'AUTORISEE'
        facture.save()
        if prestation.passage_id and prestation.statut == 'EN_ATTENTE_PAIEMENT':
            prestation.passage.statut_venue = 'EN_ATTENTE_CAISSE'
            prestation.passage.save(update_fields=['statut_venue', 'updated_at'])
    return facture

def facture_active_pour(passage):
    if passage is None:
        return None
    return (passage.factures.exclude(statut='ANNULEE')
            .order_by('-created_at', '-id').first())


def passage_transition_financiere_autorisee(passage):
    """Une venue peut-elle passer vers le médecin/service selon sa facture ?"""
    if passage is None:
        return True
    param = parametre_facturation(passage)
    if param is not None and not param.facturation_active:
        return True
    moment = getattr(param, 'moment_facturation', 'AVANT_TRIAGE') if param else 'AVANT_TRIAGE'
    if moment not in ('AVANT_TRIAGE', 'APRES_TRIAGE'):
        return True
    facture = facture_active_pour(passage)
    if facture is None:
        return True
    if facture.statut == 'AUTORISEE':
        return True
    if (facture.statut == 'PAYEE' and facture.reste_usd <= 0.001
            and facture.reste_cdf <= 0.001):
        return True
    if (facture.statut == 'PARTIELLEMENT_PAYEE' and param is not None
            and getattr(param, 'conditions_liberation', '') == 'PAIEMENT_PARTIEL'):
        return True
    return False


def consultation_transition_financiere_autorisee(consultation):
    if consultation is None:
        return True
    passages = list(consultation.passages.all())
    if not passages:
        return True
    # Seule la DERNIÈRE venue (la venue courante de l'épisode) décide de la
    # visibilité dans la file : une ancienne venue non soldée ne doit pas
    # bloquer une nouvelle venue déjà payée, ni inversement.
    def _cle(p):
        return (p.date_arrivee or date.min,
                p.heure_arrivee or time.min, p.id or 0)
    dernier = max(passages, key=_cle)
    return passage_transition_financiere_autorisee(dernier)

def passage_pret_pour_destination(passage):
    """La venue peut-elle entrer dans le service/professionnel destinataire ?

    Règle serveur : triage confirmé ET facturation non requise ou validée.
    Les circuits directs (examens, prélèvements, pharmacie, résultats) ne
    passent pas par le triage et restent soumis à leur seule règle financière.
    """
    if passage is None:
        return True
    direct = getattr(passage, 'type_venue', '') in (
        'EXAMEN', 'PRELEVEMENT', 'PHARMACIE', 'RESULTATS')
    if not direct and not getattr(passage, 'triage_confirme', False):
        return False
    return passage_transition_financiere_autorisee(passage)


def consultation_prete_pour_destination(consultation):
    if consultation is None:
        return True
    passages = list(consultation.passages.all())
    if passages:
        def _cle(p):
            return (p.date_arrivee or date.min, p.heure_arrivee or time.min, p.id or 0)
        if not passage_pret_pour_destination(max(passages, key=_cle)):
            return False
    # Une prescription/soin facturable (PrestationFacturable SOIN) n'est remise
    # à l'infirmier qu'une fois validée ou payée. Une prestation non facturable
    # ou sans prestation liée n'est pas bloquée.
    soins = PrestationFacturable.objects.filter(
        consultation=consultation, source_type='SOIN').exclude(statut='ANNULEE')
    if soins.exists():
        if soins.exclude(statut__in=('AUTORISEE', 'PAYEE')).exists():
            return False
        if soins.filter(statut='PAYEE', facture__statut='ANNULEE').exists():
            return False
    return True

def prescription_prete_pour_infirmier(prescription):
    """Une prescription facturable n'est remise à l'infirmier qu'après
    validation ou encaissement de sa prestation SOIN."""
    if prescription is None:
        return False
    soins = PrestationFacturable.objects.filter(
        source_type='SOIN', source_id=str(prescription.pk)).exclude(statut='ANNULEE')
    if not soins.exists():
        return True
    return not soins.exclude(statut__in=('AUTORISEE', 'PAYEE')).exists()


def filtrer_prescriptions_prete_infirmier(qs):
    ids = [str(i) for i in qs.values_list('id', flat=True)]
    if not ids:
        return qs
    bloques = (PrestationFacturable.objects.filter(
        source_type='SOIN', source_id__in=ids)
        .exclude(statut='ANNULEE')
        .exclude(statut__in=('AUTORISEE', 'PAYEE'))
        .values_list('source_id', flat=True))
    ids_bloques = [int(x) for x in bloques if str(x).isdigit()]
    return qs.exclude(id__in=ids_bloques) if ids_bloques else qs

def _recalculer_totaux_facture(facture):
    totaux = facture.lignes.aggregate(usd=Sum('montant_usd'), cdf=Sum('montant_cdf'))
    paye = facture.paiements.filter(statut='CONFIRME').aggregate(usd=Sum('montant_usd'), cdf=Sum('montant_cdf'))
    facture.total_usd = float(totaux['usd'] or 0)
    facture.total_cdf = float(totaux['cdf'] or 0)
    paye_usd = float(paye['usd'] or 0)
    paye_cdf = float(paye['cdf'] or 0)
    facture.reste_usd = max(0.0, facture.total_usd - paye_usd)
    facture.reste_cdf = max(0.0, facture.total_cdf - paye_cdf)
    if facture.total_usd <= 0.001 and facture.total_cdf <= 0.001:
        facture.statut = 'AUTORISEE'
    elif facture.reste_usd <= 0.001 and facture.reste_cdf <= 0.001:
        facture.statut = 'PAYEE'
    elif paye_usd > 0 or paye_cdf > 0:
        facture.statut = 'PARTIELLEMENT_PAYEE'
    else:
        facture.statut = 'EN_ATTENTE_CAISSE'
    facture.save(update_fields=['total_usd', 'total_cdf', 'reste_usd', 'reste_cdf',
                                'statut', 'updated_at'])
    return facture


def inclure_consommation_forfait(prestation, forfait, user=None):
    """Inclut une consommation dans un traitement/forfait déjà facturé.

    La consommation reste intacte (stock, quantité, trace) ; une ligne à zéro
    est ajoutée sur la facture du forfait avec la mention d'inclusion.
    """
    if prestation is None:
        raise ValueError("Consommation introuvable.")
    if forfait is None:
        raise ValueError("Forfait / traitement introuvable.")
    with transaction.atomic():
        prestation = PrestationFacturable.objects.select_for_update().get(pk=prestation.pk)
        forfait = PrestationFacturable.objects.select_for_update().get(pk=forfait.pk)
        if prestation.source_type != 'CONSOMMATION':
            raise ValueError("Seule une consommation peut être incluse dans un forfait.")
        if prestation.pk == forfait.pk:
            raise ValueError("Une consommation ne peut pas être son propre forfait.")
        if prestation.facture_id or prestation.statut in ('PAYEE', 'AUTORISEE'):
            raise ValueError("Cette consommation est déjà facturée ou payée : utilisez une régularisation.")
        if prestation.incluse_forfait:
            raise ValueError("Cette consommation est déjà incluse dans un forfait.")
        if prestation.patient_id and forfait.patient_id and prestation.patient_id != forfait.patient_id:
            raise ValueError("Le forfait et la consommation n'appartiennent pas au même patient.")
        if prestation.sirccussal_id and forfait.sirccussal_id and prestation.sirccussal_id != forfait.sirccussal_id:
            raise ValueError("Le forfait et la consommation n'appartiennent pas à la même société.")
        if forfait.statut == 'ANNULEE':
            raise ValueError("Ce forfait est annulé.")
        if not forfait.facture_id:
            raise ValueError("Le forfait doit d'abord être facturé ou couvert par une facture existante.")
        facture = forfait.facture
        if facture.statut == 'ANNULEE':
            raise ValueError("La facture du forfait est annulée.")
        ligne = LigneFacture.objects.create(
            facture=facture,
            designation=(prestation.designation + ' — Incluse dans le forfait : '
                         + (forfait.designation or 'Traitement'))[:180],
            quantite=prestation.quantite or 1,
            prix_unitaire_usd=prestation.prix_unitaire_usd or 0,
            prix_unitaire_cdf=prestation.prix_unitaire_cdf or 0,
            montant_usd=0, montant_cdf=0,
            type_regle='INCLUSE', incluse=True, incluse_forfait=True,
            forfait_libelle=(forfait.designation or 'Forfait')[:180],
        )
        prestation.facture = facture
        prestation.ligne_facture = ligne
        prestation.forfait = forfait
        prestation.incluse_forfait = True
        prestation.inclus_forfait_par = user
        prestation.statut = 'AUTORISEE'
        prestation.save(update_fields=['facture', 'ligne_facture', 'forfait',
                                       'incluse_forfait', 'inclus_forfait_par',
                                       'statut', 'updated_at'])
        _recalculer_totaux_facture(facture)
    return prestation


def facturer_consultation(consultation, user=None):
    """Facture les prestations non facturées de toute la consultation.

    Chaque prestation reste sur la facture de sa venue (aucune fusion de dette) ;
    les prestations déjà facturées ne sont jamais recréées.
    """
    if consultation is None:
        raise ValueError("Consultation requise.")
    factures = []
    with transaction.atomic():
        prestations = (PrestationFacturable.objects
                       .filter(consultation=consultation)
                       .exclude(statut='ANNULEE')
                       .exclude(statut='PAYEE')
                       .filter(facture__isnull=True)
                       .order_by('date_prestation', 'id'))
        for pr in prestations:
            if pr.incluse_forfait:
                continue
            facture = facturer_prestation(pr, user=user)
            if facture is not None and facture not in factures:
                factures.append(facture)
        # Les factures existantes de la consultation restent inchangées.
        for f in Facture.objects.filter(
                Q(consultation=consultation) | Q(passage__consultation=consultation)
                ).exclude(statut='ANNULEE').distinct():
            if f not in factures:
                factures.append(f)
    return factures


def resume_consultation(consultation):
    """Récapitulatif financier consolidé par consultation, sans nouvelle dette."""
    if consultation is None:
        return None
    factures = list(Facture.objects.filter(
        Q(consultation=consultation) | Q(passage__consultation=consultation)
    ).exclude(statut='ANNULEE').select_related('passage', 'passage__service_soin')
        .prefetch_related('lignes', 'paiements').distinct().order_by('created_at', 'id'))
    venues = {}
    total_usd = total_cdf = paye_usd = paye_cdf = reste_usd = reste_cdf = 0.0
    for f in factures:
        passage = f.passage
        cle = passage.pk if passage else ('consultation', f.pk)
        data = venues.setdefault(cle, {
            'passage': passage, 'numero_venue': (getattr(passage, 'numero_venue', None)
                                                 or (f'Venue #{passage.pk}' if passage else 'Sans venue')),
            'date': (passage.date_arrivee if passage else (f.created_at.date() if f.created_at else None)),
            'service': (getattr(getattr(passage, 'service_soin', None), 'designation', None)
                        or (f.service.designation if f.service else '—')),
            'factures': [], 'total_usd': 0.0, 'total_cdf': 0.0,
            'paye_usd': 0.0, 'paye_cdf': 0.0, 'reste_usd': 0.0, 'reste_cdf': 0.0,
            'statut': 'PAYEE',
        })
        p_usd = sum(float(p.montant_usd or 0) for p in f.paiements.all() if p.statut == 'CONFIRME')
        p_cdf = sum(float(p.montant_cdf or 0) for p in f.paiements.all() if p.statut == 'CONFIRME')
        data['factures'].append(f)
        data['total_usd'] += float(f.total_usd or 0); data['total_cdf'] += float(f.total_cdf or 0)
        data['paye_usd'] += p_usd; data['paye_cdf'] += p_cdf
        data['reste_usd'] += float(f.reste_usd or 0); data['reste_cdf'] += float(f.reste_cdf or 0)
        if f.statut != 'PAYEE':
            data['statut'] = f.statut
        total_usd += float(f.total_usd or 0); total_cdf += float(f.total_cdf or 0)
        paye_usd += p_usd; paye_cdf += p_cdf
        reste_usd += float(f.reste_usd or 0); reste_cdf += float(f.reste_cdf or 0)
    prestations_non_facturees = (PrestationFacturable.objects
                                 .filter(consultation=consultation, facture__isnull=True)
                                 .exclude(statut__in=('ANNULEE', 'PAYEE')))
    return {
        'consultation': consultation,
        'venues': list(venues.values()),
        'factures': factures,
        'total_usd': round(total_usd, 2), 'total_cdf': round(total_cdf, 2),
        'paye_usd': round(paye_usd, 2), 'paye_cdf': round(paye_cdf, 2),
        'reste_usd': round(reste_usd, 2), 'reste_cdf': round(reste_cdf, 2),
        'non_facturees': list(prestations_non_facturees),
        'financierement_soldee': bool(factures) and reste_usd <= 0.001 and reste_cdf <= 0.001,
    }

def creer_prestation_acte_observation(observation_acte, user=None):
    """Transmet un acte réellement réalisé à la facturation s'il est séparé.

    Les actes INCLUSE ou NON_FACTURE restent tracés dans l'observation mais ne
    créent aucune ligne à payer. Les produits d'ordonnance ne passent jamais ici.
    """
    if observation_acte is None:
        return None
    acte = observation_acte.acte
    if acte is None or getattr(acte, 'mode_facturation', 'SEPAREE') != 'SEPAREE':
        return None
    source_id = 'OBS%s-ACTE%s' % (observation_acte.observation_id, observation_acte.acte_id)
    existante = PrestationFacturable.objects.filter(
        source_type='ACTE', source_id=source_id).first()
    if existante is not None:
        return existante
    obs = observation_acte.observation
    traitement = getattr(obs, 'traitement', None)
    consultation = getattr(traitement, 'consultation', None) or observation_acte.consultation
    passage = (observation_acte.passage or (consultation.dernier_passage if consultation else None))
    patient = (observation_acte.patient
               or (consultation.patient if consultation else None))
    if patient is None:
        return None
    return PrestationFacturable.objects.create(
        source_type='ACTE', source_id=source_id,
        patient=patient, passage=passage, consultation=consultation,
        service_origine=(consultation.service_soin if consultation else None),
        service_destination=(consultation.service_soin if consultation else None),
        designation=('Acte : ' + acte.libelle)[:180],
        quantite=1,
        prix_unitaire_usd=float(observation_acte.tarif_usd or 0),
        prix_unitaire_cdf=float(observation_acte.tarif_cdf or 0),
        montant_usd=float(observation_acte.tarif_usd or 0),
        montant_cdf=float(observation_acte.tarif_cdf or 0),
        statut='A_FACTURER',
        date_prestation=observation_acte.date_heure or timezone.now(),
        user=user or observation_acte.professionnel,
        sirccussal=(observation_acte.sirccussal or getattr(patient, 'sirccussal', None)),
        observation='Acte réalisé sur observation #%s — code %s' % (
            observation_acte.observation_id, acte.code),
    )

def creer_prestation_type_traitement_direct(traitement, user=None):
    """Prestation SOIN du type de traitement pour une prise en charge directe."""
    if traitement is None or not getattr(traitement, 'type_traitement_id', None):
        return None
    type_traitement = traitement.type_traitement
    if type_traitement is None or not getattr(type_traitement, 'facturable', True):
        return None
    texte = ((type_traitement.code or '') + ' ' + (type_traitement.designation or '')).lower()
    if 'externe' in texte:
        return None
    source_id = 'TRAITEMENT-%s' % traitement.pk
    existante = PrestationFacturable.objects.filter(
        source_type='SOIN', source_id=source_id).first()
    if existante is not None:
        return existante
    consultation = getattr(traitement, 'consultation', None)
    passage = consultation.dernier_passage if consultation is not None else None
    service = consultation.service_soin if consultation is not None else None
    param = parametre_facturation(passage) if passage is not None else None
    if not _service_facturable(param, service):
        return None
    patient = consultation.patient if consultation is not None else None
    if patient is None:
        return None
    regle = trouver_regle_tarifaire(
        service, None, timezone.localdate(), traitement.sirccussal,
        type_traitement=type_traitement)
    type_regle = regle.type_regle if regle else 'FACTURABLE'
    usd = 0.0 if type_regle in ('GRATUITE', 'INCLUSE') else (float(regle.montant_usd or 0) if regle else 0.0)
    cdf = 0.0 if type_regle in ('GRATUITE', 'INCLUSE') else (float(regle.montant_cdf or 0) if regle else 0.0)
    return PrestationFacturable.objects.create(
        source_type='SOIN', source_id=source_id,
        patient=patient, passage=passage, consultation=consultation,
        service_origine=service, service_destination=service,
        designation=('Type de traitement : %s' % (type_traitement.designation or type_traitement.code))[:180],
        quantite=1, prix_unitaire_usd=usd, prix_unitaire_cdf=cdf,
        montant_usd=usd, montant_cdf=cdf,
        statut=('AUTORISEE' if type_regle in ('GRATUITE', 'INCLUSE') else 'A_FACTURER'),
        date_prestation=timezone.now(),
        user=user or traitement.user,
        sirccussal=(traitement.sirccussal or getattr(consultation, 'sirccussal', None)),
        observation='Prise en charge directe — type de traitement #%s' % traitement.pk)
