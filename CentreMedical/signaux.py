"""LA COPIE AUTOMATIQUE DES CONSTANTES D'UN PASSAGE VERS LA FEUILLE DE SURVEILLANCE.

POURQUOI UN SIGNAL PLUTÔT QU'UN APPEL DANS LA VUE. Les passages se créent à
plusieurs endroits — la prise en charge (`InsertDate`), les transferts, les
commandes de reprise — et chacun devrait penser à recopier ses constantes. Il
suffit qu'un seul l'oublie pour qu'un relevé disparaisse de la feuille de
surveillance sans que personne ne s'en aperçoive : une donnée médicale absente
ne se voit pas, elle se croit inexistante. Branché sur l'enregistrement du
passage lui-même, le signal ne peut pas être oublié.

IL N'ÉCRASE RIEN. `update_or_create` vise UNE ligne par passage, garantie par la
contrainte `uniq_mesure_pour_passage` : rejouer le signal (correction d'un
passage, reprise de données) met la ligne miroir à jour sans jamais en créer une
seconde. Les mesures indépendantes (`passage` NULL) ne sont jamais touchées.

IL NE SUPPRIME RIEN. Un passage dont on efface les constantes garde la mesure
déjà relevée : c'est ce qui a été noté ce jour-là, et l'historique d'un patient
ne se réécrit pas. Le signal n'écrit que lorsqu'il y a de vraies constantes à
relever, ce qui écarte les zéros du formulaire laissé vide.
"""

import logging
import threading
import time
from datetime import timedelta

from django.core.signals import request_started
from django.db import transaction
from django.db.models import Q
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone

from .models import (ConsommationAccessoire, Consultation, ExamEffectuez, PrescriptionMedicale,
                     MesureSignesVitaux, Passage, VenteExterne)
from .services_consultation import cloturer_consultation

logger = logging.getLogger(__name__)

# Les mesures que la feuille de surveillance reprend d'une venue. `poids`,
# `taille`, `etat_general`, `niveau_douleur` et `niveau_urgence` restent sur le
# passage : ils ne figurent pas sur la feuille, et les recopier ici créerait des
# lignes vides.
CHAMPS_RELEVES = ('temperature', 'tention', 'pouls',
                  'frequence_respiratoire', 'saturation')


def a_des_mesures_a_relever(passage):
    """Le passage porte-t-il au moins une des mesures que la feuille reprend ?

    `Passage.a_des_constantes()` répond pour les DIX constantes, dont le poids
    et la taille que la feuille n'affiche pas : s'en servir ici créerait une
    ligne sans aucune mesure pour un passage où seul le poids a été noté. On
    applique donc la MÊME règle de repli (`CONSTANTES_PLACEHOLDER`, qui écarte
    les « 0 » du formulaire laissé vide), mais aux seuls champs recopiés.
    """
    if passage is None:
        return False
    for champ in CHAMPS_RELEVES:
        valeur = str(getattr(passage, champ, '') or '').strip()
        if not valeur:
            continue
        if champ in ('temperature', 'tention') and valeur in Passage.CONSTANTES_PLACEHOLDER:
            continue
        return True
    return False


@receiver(post_save, sender=Passage)
def copier_constantes_du_passage(sender, instance, **kwargs):
    """Recopie les constantes d'une venue dans la feuille de surveillance.

    Les cinq mesures partagées sont copiées telles quelles. `patient`,
    `consultation`, `medecin` et `sirccussal` suivent le passage : la mesure est
    celle de CETTE venue, et la société ne se déduit jamais de l'utilisateur de
    la requête — une tâche de fond n'en a pas, et une mesure se rattacherait
    alors à la mauvaise société.

    `obs` n'est PAS alimenté : `Passage` ne porte pas d'observation libre, et
    recopier `etat_general` dedans mélangerait deux notions distinctes. La
    colonne reste vide pour un relevé de passage, et se remplit sur une mesure
    indépendante.
    """
    if not a_des_mesures_a_relever(instance):
        return

    MesureSignesVitaux.objects.update_or_create(
        passage=instance,
        origine='PASSAGE',
        defaults={
            'patient': instance.patient,
            'consultation': instance.consultation,
            'medecin': instance.medecin,
            'infirmiere': instance.infirmiere,
            'sirccussal': instance.sirccussal,
            'date': instance.date_arrivee,
            'heure': instance.heure_arrivee,
            'temperature': instance.temperature,
            'tention': instance.tention,
            'pouls': instance.pouls,
            'frequence_respiratoire': instance.frequence_respiratoire,
            'saturation': instance.saturation,
        },
    )


# ===========================================================================
# TÂCHE 121, §3 — CLÔTURE AUTOMATIQUE DES CONSULTATIONS ABANDONNÉES
# ===========================================================================
# Une consultation ouverte pendant plus de cinq jours SANS PRISE EN CHARGE est
# fermée automatiquement. « Prise en charge » ne veut pas dire « une fiche
# existe » : le passage initial est créé par la réception pour TOUTE
# consultation, et l'affectation d'un médecin ou d'une infirmière ne prouve pas
# que le parcours médical a commencé. Les marqueurs retenus sont donc des
# ACTES RÉELLEMENT ENREGISTRÉS :
#
#   * un diagnostic, une prescription ou une demande d'examen ;
#   * un rapport d'examen (le laboratoire a validé) ;
#   * une étape de consultation TERMINÉE qui n'est pas automatique (les étapes
#     « auto » sont terminées dès la création et ne prouvent rien) ;
#   * un traitement infirmier réellement pris en charge (date de prise en
#     charge, ou statut sorti de « À faire ») ;
#   * une réouverture : le dossier a déjà été suivi.
#
# La tâche planifiée s'appuie sur `request_started` (architecture à signaux du
# projet, sans Celery) : au plus une vérification par heure et par processus.
# La fermeture est IDEMPOTENTE — verrou de ligne, relecture du statut — et la
# commande `cloturer_consultations_anciennes` permet aussi un cron classique.

MOTIF_CLOTURE_AUTOMATIQUE = (
    "Clôture automatique — consultation restée ouverte plus de 5 jours "
    "sans prise en charge.")
SEUIL_JOURS = 5
INTERVALLE_VERIFICATION = 3600          # secondes, par processus
LIMITE_PAR_PASSAGE = 200                # borne le travail d'une vérification

_verrou = threading.Lock()
_derniere_verification = 0.0


def consultation_prise_en_charge(consultation):
    """Le parcours médical de cette consultation a-t-il réellement commencé ?

    LE PASSAGE INITIAL NE COMPTE PAS : la réception le crée pour TOUTE
    consultation, au moment même de l'ouverture. En revanche, une VENUE
    SUPPLÉMENTAIRE (le patient est revenu) est une prise en charge réelle, de
    même qu'une venue postérieure à la date d'ouverture.
    """
    passages = list(consultation.passages.order_by('id'))
    if len(passages) > 1:
        return True
    if (passages and consultation.created_at
            and passages[0].date_arrivee
            and passages[0].date_arrivee > consultation.created_at.date()):
        return True
    if consultation.diagnostique_set.exists():
        return True
    if consultation.prescriptions.exists():
        return True
    if consultation.exameffectuez_set.exists():
        return True
    if consultation.rapports_examens.exists():
        return True
    if (consultation.consultationetape_set
            .filter(statut='TERMINEE', etape__auto_terminee=False).exists()):
        return True
    if (consultation.traitements_infirmiers
            .filter(Q(date_prise_en_charge__isnull=False)
                    | ~Q(statut='A_FAIRE')).exists()):
        return True
    if consultation.reouvertures.exists():
        return True
    return False


def fermer_consultations_sans_prise_en_charge(limite=None):
    """Clôture les consultations ouvertes depuis plus de 5 jours sans acte.

    Rend la liste des identifiants effectivement fermés. Rejouable sans risque :
    la ligne est verrouillée et son statut relu avant l'écriture, et une
    consultation déjà clôturée n'est jamais reprise.
    """
    seuil = timezone.now() - timedelta(days=SEUIL_JOURS)
    a_examiner = (Consultation.objects
                  .filter(statut='EN_COURS', date_cloture__isnull=True,
                          created_at__lt=seuil)
                  .order_by('created_at', 'id'))
    if limite:
        a_examiner = a_examiner[:limite]

    fermees = []
    for consultation in a_examiner:
        if consultation_prise_en_charge(consultation):
            continue
        with transaction.atomic():
            # DERNIÈRE VÉRIFICATION SOUS VERROU : deux processus ne peuvent
            # pas clôturer la même ligne, et la seconde écriture ne réécrit pas
            # la date de la première.
            a_cloturer = (Consultation.objects.select_for_update()
                          .filter(pk=consultation.pk, statut='EN_COURS',
                                  date_cloture__isnull=True).first())
            if a_cloturer is None:
                continue
            if consultation_prise_en_charge(a_cloturer):
                continue
            cloturer_consultation(a_cloturer, user=None,
                                  motif_cloture=MOTIF_CLOTURE_AUTOMATIQUE)
            fermees.append(a_cloturer.pk)
    return fermees


@receiver(request_started)
def verifier_consultations_anciennes(sender, **kwargs):
    """Vérification opportuniste, au plus une fois par heure et par processus.

    Un signal Django n'a pas d'horloge : il ne peut pas réveiller le processus.
    On profite donc du démarrage d'une requête, avec un verrou et un intervalle.
    La commande de gestion reste disponible pour un cron si l'installation
    préfère une exécution planifiée stricte.
    """
    global _derniere_verification
    maintenant = time.monotonic()
    if maintenant - _derniere_verification < INTERVALLE_VERIFICATION:
        return
    if not _verrou.acquire(blocking=False):
        return
    try:
        # Recontrôle après acquisition : un autre thread a pu passer entre-temps.
        if maintenant - _derniere_verification < INTERVALLE_VERIFICATION:
            return
        _derniere_verification = maintenant
        fermees = fermer_consultations_sans_prise_en_charge(
            limite=LIMITE_PAR_PASSAGE)
        if fermees:
            logger.info("Clôture automatique (tâche 121) : %d consultation(s) "
                        "fermée(s) : %s", len(fermees), fermees)
    except Exception:
        # Une panne de cette vérification ne doit jamais empêcher une requête
        # médicale de se servir. L'erreur reste dans les logs.
        logger.exception("La clôture automatique des consultations a échoué.")
    finally:
        _verrou.release()


@receiver(post_save, sender=ExamEffectuez)
def creer_prestation_examen_signal(sender, instance, created, **kwargs):
    if not created or kwargs.get('raw'):
        return
    try:
        from .facturation import creer_prestation_examen
        creer_prestation_examen(instance, user=instance.user)
    except Exception:
        logger.exception("Création de la prestation d'examen impossible.")


@receiver(post_save, sender=ConsommationAccessoire)
def creer_prestation_consommation_signal(sender, instance, created, **kwargs):
    if kwargs.get('raw'):
        return
    # Une consommation sans patient ni consultation (société/succursale/
    # service/salle) est exclue par `creer_prestation_consommation`.
    try:
        from .facturation import creer_prestation_consommation
        creer_prestation_consommation(instance, user=instance.user)
    except Exception:
        logger.exception("Création de la prestation de consommation impossible.")


@receiver(post_save, sender=PrescriptionMedicale)
def creer_prestation_soin_signal(sender, instance, created, **kwargs):
    if kwargs.get('raw') or not instance.infirmiere_id:
        return
    try:
        from .facturation import creer_prestation_soin
        creer_prestation_soin(instance, user=instance.user)
    except Exception:
        logger.exception("Création de la prestation de soin impossible.")


@receiver(post_save, sender=VenteExterne)
def creer_prestation_pharmacie_signal(sender, instance, created, **kwargs):
    if not created or kwargs.get('raw') or instance.annulee:
        return
    try:
        from .models import PrestationFacturable
        PrestationFacturable.objects.get_or_create(
            source_type='PHARMACIE', source_id=str(instance.pk),
            defaults={
                'patient': instance.patient,
                'designation': 'Vente pharmacie %s' % instance.reference,
                'quantite': 1,
                'montant_usd': float(instance.total_usd or 0),
                'montant_cdf': float(instance.total_cdf or 0),
                'prix_unitaire_usd': float(instance.total_usd or 0),
                'prix_unitaire_cdf': float(instance.total_cdf or 0),
                'statut': 'A_FACTURER',
                'user': instance.user,
                'sirccussal': instance.sirccussal,
            })
    except Exception:
        logger.exception("Création de la prestation pharmacie impossible.")
