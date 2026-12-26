# -*- coding: utf-8 -*-
"""
Suivi des administrations de médicaments (traçabilité infirmière).

- AdministrationMedicament : occurrence attendue (ligne + date + moment + ordre).
- SuiviAdministration : événement IMMUABLE (relève possible, historique conservé).

Règles : statut EFFECTUE / NON_EFFECTUE ; motif OBLIGATOIRE si NON_EFFECTUE ;
l'infirmière est enregistrée automatiquement depuis l'utilisateur connecté.
"""
import json
from datetime import date as date_cls, timedelta

from django.shortcuts import render
from django.http import JsonResponse
from django.utils import timezone
from django.contrib.auth.decorators import login_required

from stock.contexts import session_active

from .models import (PrescriptionLigne, AdministrationMedicament, SuiviAdministration,
                     RapportSurveillanceInfirmiere, Medecin, MOMENTS_ADMINISTRATION,
                     # Échéance d'un moment : sert au soldage automatique, et au
                     # calcul en mémoire du mode lecture seule (tâche 53).
                     echeance_moment,
                     # Profondeur maximale du rattrapage des jours écoulés.
                     RETARD_MAX_JOURS,
                     # Périmètre « patients du médecin » : même règle que
                     # l'espace Consultation, définie une seule fois.
                     consultations_du_medecin,
                     # …et son pendant par PATIENT, pour l'historique d'un
                     # dossier (tâche 55) : là, on ne part plus des
                     # consultations du médecin mais du patient lui-même.
                     patients_du_medecin)

from django.db.models import Count, Prefetch, Q, Subquery


@login_required
def ligne_traitement_detail(request):
    """GET ?ligne_id= -> tout le contexte d'une ligne de traitement (tâche 35, étape 12).

    Répond à la question que se pose l'infirmière devant un traitement :
    « pourquoi celui-ci existe-t-il, et à quelle consultation / quelle étape
    appartient-il ? ». On remonte donc TOUTE la chaîne — patient, consultation,
    venue, étape, prescription, autres lignes de la même prescription — puis
    l'historique des actes déjà enregistrés sur cette ligne.

    Rien n'est recalculé côté écran : les libellés de moments, le statut du
    traitement et l'auteur de chaque acte viennent d'ici.
    """
    # Import local : `views` importe déjà les modèles, l'importer au niveau du
    # module créerait un cycle. Le calcul d'âge reste ainsi défini à UN endroit.
    from .views import _age_texte

    ligne = (PrescriptionLigne.objects
             .filter(id=request.GET.get('ligne_id'))
             .select_related('prescription', 'prescription__consultation',
                             'prescription__consultation__patient',
                             'prescription__consultation__medecin',
                             'prescription__passage', 'prescription__passage__motif',
                             'prescription__etape', 'prescription__etape__etape',
                             'prescription__emplacement',
                             'produit')
             .first())
    if ligne is None:
        return JsonResponse({'error': 'Ligne de traitement introuvable.'},
                            status=404, safe=False)

    presc = ligne.prescription
    consult = presc.consultation if presc else None
    # Cloisonnement par SOCIÉTÉ, et par le MÊME helper que les autres écrans de
    # détail : une règle, une définition. Import local, comme `_age_texte` plus
    # bas — `views` importe déjà ce module par `urls`, un import en tête
    # créerait un cycle.
    from .views import _refus_si_hors_societe
    refus = _refus_si_hors_societe(request.user, ligne, 'Ce traitement')
    if refus:
        return JsonResponse({'error': refus}, status=403, safe=False)

    # Une prescription est nominative : l'infirmière n'ouvre que les siennes.
    if (session_active(request) == 'INFIRMIER'
            and not request.user.is_superuser
            and (presc is None or presc.infirmiere_id != request.user.id)):
        return JsonResponse({
            'error': "Cette prescription n'est pas affectée à votre compte.",
        }, status=403, safe=False)
    if (session_active(request) == 'INFIRMIER' and not request.user.is_superuser):
        from .facturation import prescription_prete_pour_infirmier
        if not prescription_prete_pour_infirmier(presc):
            return JsonResponse({'error': "Cette prescription est en attente de validation de la facturation."},
                                status=403, safe=False)

    # Rang de la venue, dans l'ordre d'affichage habituel.
    passage_numero = None
    if presc and presc.passage_id and consult:
        for i, pid in enumerate(consult.passages
                                .order_by('date_arrivee', 'heure_arrivee', 'id')
                                .values_list('id', flat=True), start=1):
            if pid == presc.passage_id:
                passage_numero = i
                break

    libelles = dict(MOMENTS_ADMINISTRATION)

    # Historique des actes de CETTE ligne : le dernier événement de chaque
    # administration attendue, du plus récent au plus ancien. C'est la partie
    # « administrations déjà réalisées » de la demande.
    actes = []
    for adm in (AdministrationMedicament.objects.filter(ligne=ligne)
                .prefetch_related('suivi')
                .order_by('-date', 'moment')):
        dernier = adm.suivi.order_by('-date_heure', '-id').first()
        actes.append({
            'date': adm.date.strftime('%d/%m/%Y') if adm.date else '',
            'moment': adm.moment,
            'moment_libelle': libelles.get(adm.moment, adm.moment),
            'statut': dernier.get_statut_display() if dernier else 'En attente',
            'statut_code': dernier.statut if dernier else 'EN_ATTENTE',
            # L'auteur : l'infirmière qui a posé cet acte.
            'par': ((dernier.infirmiere.get_full_name() or dernier.infirmiere.username)
                    if dernier and dernier.infirmiere else ''),
            'le': (dernier.date_heure.strftime('%d/%m/%Y %H:%M')
                   if dernier and dernier.date_heure else ''),
            'motif': (dernier.motif or '') if dernier else '',
            'observation': (dernier.observation or '') if dernier else '',
        })

    return JsonResponse({
        'ligne': {
            'id': ligne.id,
            'medicament': ligne.medicament or (ligne.produit.designation if ligne.produit else ''),
            'produit': ligne.produit.designation if ligne.produit else '',
            'quantite': ligne.quantite or '',
            'posologie': ligne.posologie or '',
            'frequence': ligne.frequence or '',
            'moments': [libelles.get(m, m) for m in ligne.liste_moments()],
            'duree_jours': ligne.duree_jours,
            'remarques': ligne.remarques or '',
            # « Statut du traitement » : la source est le modèle, pas un calcul
            # d'écran (jours restants, dernier jour, terminé).
            'suivi': ligne.suivi_jours(),
            'progression': ligne.progression,
            'administrations': actes,
        },
        # Autres lignes de la MÊME prescription : l'infirmière voit l'ordonnance
        # entière, sans changer d'écran.
        'prescription': {
            'id': presc.id if presc else None,
            'date': (presc.date_prescription.strftime('%d/%m/%Y %H:%M')
                     if presc and presc.date_prescription else ''),
            # Libellé depuis le RÉFÉRENTIEL : le type est une clé, plus un texte
            # à choix figés (tâche 38).
            'type_traitement': str(presc.type_traitement) if presc and presc.type_traitement else '',
            'emplacement': str(presc.emplacement) if presc and presc.emplacement else '',
            'autres_lignes': ([{
                'id': l.id,
                'medicament': l.medicament or (l.produit.designation if l.produit else ''),
                'duree_jours': l.duree_jours,
                'moments': [libelles.get(m, m) for m in l.liste_moments()],
            } for l in presc.lignes.exclude(id=ligne.id)] if presc else []),
        },
        'patient': {
            'id': consult.patient_id if consult else None,
            'nom': consult.patient.nom if consult and consult.patient else '',
            'age': _age_texte(consult.patient.date_nais if consult and consult.patient else None),
            # Identité complète, comme dans les autres écrans de détail :
            # l'infirmière lit le groupe sanguin avant d'administrer.
            'sexe': (consult.patient.sexe_libelle or '') if consult and consult.patient else '',
            'profession': ((consult.patient.profession or '')
                           if consult and consult.patient else ''),
            'groupe_sanguin': ((consult.patient.get_groupe_sanguin_display() or '')
                               if consult and consult.patient else ''),
        },
        'consultation': {
            'id': consult.id if consult else None,
            'fiche': (consult.numeFiche or '') if consult else '',
            'debut': (consult.created_at.strftime('%d/%m/%Y %H:%M')
                      if consult and consult.created_at else ''),
            'statut': consult.get_statut_display() if consult else '',
            'motif_initial': (consult.patient.plainte or '') if consult and consult.patient else '',
            'medecin': consult.medecin.Nom if consult and consult.medecin else '',
        },
        # Origine : l'étape qui a produit le traitement, et la venue concernée.
        'etape': (presc.etape.etape.designation
                  if presc and presc.etape and presc.etape.etape else ''),
        'etape_date': (presc.etape.date_fin.strftime('%d/%m/%Y %H:%M')
                       if presc and presc.etape and presc.etape.date_fin else ''),
        'passage': ({
            'numero': passage_numero,
            'date': presc.passage.date_arrivee.strftime('%d/%m/%Y') if presc.passage.date_arrivee else '',
            'heure': presc.passage.heure_arrivee.strftime('%H:%M') if presc.passage.heure_arrivee else '',
            'motif': presc.passage.motif.designation if presc.passage.motif else '',
            # SIGNES VITAUX DE CETTE VENUE. L'infirmière qui administre un
            # traitement doit pouvoir lire l'état du patient au moment où il a
            # été prescrit — c'est ce qui donne son sens à la prescription. Ils
            # sont nommés ICI avec les mêmes clés que dans `consultation_detail`
            # (views.py) : deux écrans qui montrent la même chose doivent la
            # nommer pareil, sinon une constante devient introuvable d'un écran
            # à l'autre.
            'constantes': constantes_du_passage(presc.passage),
        } if presc and presc.passage else None),
    }, safe=False)


def constantes_du_passage(passage):
    """Les dix signes vitaux d'une venue, sous des clés nommées.

    Renvoie un dict complet (clés présentes, valeurs vides comprises) plutôt
    qu'un dict partiel : l'écran décide de ce qu'il masque, et une clé absente
    ferait planter le rendu au lieu d'afficher un tiret.
    """
    if passage is None:
        return {}
    return {
        'temperature': passage.temperature or '',
        'tention': passage.tention or '',
        'poids': passage.poids or '',
        'pouls': passage.pouls or '',
        'saturation': passage.saturation or '',
        'frequence_respiratoire': passage.frequence_respiratoire or '',
        'taille': passage.taille or '',
        'etat_general': passage.etat_general or '',
        'niveau_douleur': passage.niveau_douleur or '',
        'niveau_urgence': passage.niveau_urgence or '',
    }


_CODES = {c[0] for c in MOMENTS_ADMINISTRATION}
_STATUTS = {s[0] for s in SuiviAdministration.STATUTS}


def _exige_observation_infirmiere(ligne):
    """L'observation infirmière est-elle exigée avant d'administrer cette ligne ?

    Règle : elle ne l'est que si la décision COURANTE de la consultation
    maintient le patient dans le circuit de soins (voir
    `CODES_CIRCUIT_INFIRMIER`). Une consultation libérée ou transférée autorise
    un suivi libre, sans fiche d'observation.

    En cas de doute — pas de prescription, pas de consultation rattachée, aucune
    décision enregistrée — on CONSERVE l'exigence d'origine. Alléger une règle
    par défaut serait le mauvais sens de l'erreur : mieux vaut une fiche
    réclamée à tort qu'une administration tracée sans observation.
    """
    from .models import CODES_CIRCUIT_INFIRMIER
    # Import local : `views` importe déjà les modèles, l'importer au niveau du
    # module créerait un cycle. La règle de « décision courante » reste ainsi
    # définie à UN seul endroit.
    from .views import _decision_consultation

    prescription = ligne.prescription
    consult = prescription.consultation if prescription else None
    if consult is None:
        return True
    decision = _decision_consultation(consult)
    if decision is None:
        return True
    return (decision.code or '') in CODES_CIRCUIT_INFIRMIER


def _est_infirmiere(user):
    if not user or not user.is_authenticated:
        return False
    return user.is_superuser or user.affectation.filter(location='INFIRMIER').exists()


def assurer_administrations_jour(ligne, date_jour):
    """Crée (si absentes) les administrations attendues d'une ligne pour un jour.

    Une administration par moment configuré (MATIN/MIDI/SOIR), ordre 1.
    Idempotent — ne touche jamais aux événements de suivi existants.

    Seuls les JOURS DUS sont pourvus (`jours_dus()`) : un jour creux d'un
    traitement « un jour sur deux » n'attend rien, il ne doit donc pas recevoir
    d'occurrence — sinon le suivi réclamerait des prises que le médecin n'a
    jamais prescrites. La fenêtre prescrite borne l'ensemble (l'historique déjà
    saisi reste intact).
    """
    if date_jour not in ligne.jours_dus():
        return []

    crees = []
    for moment in ligne.liste_moments():
        obj, _ = AdministrationMedicament.objects.get_or_create(
            ligne=ligne, date=date_jour, moment=moment, ordre=1)
        crees.append(obj)
    return crees


# Marqueur des occurrences constatées « non effectuées » par le système, faute
# d'acte à l'échéance. C'est le motif que la fiche de suivi affiche, et celui sur
# lequel un rapport peut filtrer.
MOTIF_DEPASSEE = 'Date dépassée'


def basculer_administrations_depassees(administrations, journal_connu_vide=False):
    """Déclare « non effectuée » toute occurrence dont l'échéance est passée.

    Contrainte de départ : l'occurrence d'hier restait EN_ATTENTE indéfiniment.
    Rien ne la soldait jamais, si bien qu'une tournée oubliée ne se distinguait
    pas d'une tournée à venir, et qu'aucun état ne disait la vérité.

    Le basculement est IDEMPOTENT et ne se fait qu'UNE fois par occurrence : il
    n'écrit que si aucun événement n'existe. C'est ce qui permet à l'infirmière
    de reprendre ensuite le soin — un NON_EFFECTUE n'a jamais bloqué personne
    (`moment_est_effectue` ne regarde que les EFFECTUE), et le nouvel acte
    s'ajoute au journal sans effacer cette trace.

    DÉCLENCHÉ À LA LECTURE, comme `assurer_administrations_jour` qui crée déjà
    les occurrences au même moment : le projet n'a pas de planificateur, et la
    règle doit tenir sans qu'on installe une tâche planifiée à surveiller.

    `infirmiere` reste VIDE sur cet événement : personne ne l'a posé. C'est ce
    qui distingue, en base, un constat automatique d'une déclaration humaine.

    `journal_connu_vide` : l'appelant a DÉJÀ filtré les occurrences sans aucun
    événement (annotation `Count`) — inutile de relire le journal une fois par
    occurrence, ce qui ferait autant de requêtes que d'occurrences en retard.
    """
    maintenant = timezone.now()
    evenements = []
    for a in administrations:
        if not a.est_depassee(maintenant):
            continue
        # `a.suivi.all()` est préchargé par l'appelant : on lit le journal en
        # mémoire plutôt que d'interroger la base une fois par occurrence.
        if not journal_connu_vide and a.suivi.all():
            continue
        evenements.append(SuiviAdministration(
            administration=a,
            infirmiere=None,
            statut='NON_EFFECTUE',
            motif=MOTIF_DEPASSEE,
            hors_delai=True,
            date_heure=maintenant,
            sirccussal=a.ligne.sirccussal if a.ligne_id else None,
        ))
    if evenements:
        SuiviAdministration.objects.bulk_create(evenements)
    return len(evenements)


def _reste_des_actes_du_jour(jour, infirmiere, ligne_exclue=None, moment_exclu=None):
    """Reste-t-il un acte attendu AUJOURD'HUI qui ne soit pas encore soldé ?

    Sert à ne proposer la fiche d'observation qu'à la FIN de la tournée.

    Le calcul part des LIGNES et de leurs moments attendus, pas des
    `AdministrationMedicament` existantes : celles-ci ne sont créées
    qu'à la LECTURE du suivi (`assurer_administrations_jour`). Compter les lignes
    d'administration reviendrait donc à ignorer un acte attendu que personne n'a
    encore affiché — et la fiche serait proposée alors que la tournée n'est pas
    finie.

    Un moment est SOLDÉ dès qu'il porte un événement définitif : EFFECTUE ou
    NON_EFFECTUE (la relève doit pouvoir reprendre un soin déclaré non fait).

    `ligne_exclue` / `moment_exclu` écartent l'acte en cours d'enregistrement : il
    n'a pas encore son événement au moment du contrôle et se compterait lui-même
    comme « restant ».

    Périmètre : celui de l'écran « Suivi des traitements » — les prescriptions
    attribuées à cette infirmière ; un superutilisateur, qui voit tout, est
    évalué sur l'ensemble.
    """
    lignes = PrescriptionLigne.objects.select_related('prescription')
    if not infirmiere.is_superuser:
        lignes = lignes.filter(prescription__infirmiere=infirmiere)

    for ligne in lignes:
        if not ligne.dans_la_duree(jour):
            continue  # durée prescrite dépassée : plus aucun acte attendu
        for moment in ligne.liste_moments():
            if ligne_exclue is not None and ligne.id == ligne_exclue.id and moment == moment_exclu:
                continue
            adm = ligne.administrations.filter(date=jour, moment=moment).first()
            if adm is not None and adm.statut_courant in ('EFFECTUE', 'NON_EFFECTUE'):
                continue  # journée soldée pour ce moment
            return True
    return False


@login_required
def suivi_administration_enregistrer(request):
    """POST -> enregistre un événement de suivi (ajout IMMUABLE).

    Champs : ligne_id, date, moment, statut, [motif], [observation].
    """
    if request.method != 'POST':
        return JsonResponse({'error': 'Méthode non autorisée.'}, status=405, safe=False)
    if not _est_infirmiere(request.user):
        return JsonResponse({'error': 'Seule une infirmière peut enregistrer un suivi.'},
                            status=403, safe=False)

    def _f(c): return (request.POST.get(c) or '').strip()

    ligne = PrescriptionLigne.objects.select_related('prescription', 'prescription__consultation').filter(
        id=_f('ligne_id')).first()
    if not ligne:
        return JsonResponse({'error': 'Ligne de traitement introuvable.'}, status=404, safe=False)

    # L'ACCÈS D'ABORD, LA RÈGLE MÉTIER ENSUITE.
    #
    # Cloisonnement : le contrôle du rôle dit QUI peut enregistrer un suivi (une
    # infirmière), pas SUR QUELLE société. Sans ce filtre, une infirmière
    # inscrivait une administration sur l'ordonnance d'une autre société — une
    # ÉCRITURE, donc, et pas seulement une lecture de trop.
    # Même règle et même helper que `ligne_traitement_detail`, juste au-dessus.
    #
    # L'ORDRE COMPTE : un compte d'une autre société doit recevoir « hors de
    # votre société » (403) et rien de plus. Répondre « ce traitement est
    # externe » lui apprendrait quelque chose sur une prescription qu'il n'a pas
    # le droit de voir.
    from .views import _refus_si_hors_societe
    refus = _refus_si_hors_societe(request.user, ligne, 'Ce traitement')
    if refus:
        return JsonResponse({'error': refus}, status=403, safe=False)

    if (session_active(request) == 'INFIRMIER'
            and not request.user.is_superuser
            and ligne.prescription
            and ligne.prescription.infirmiere_id != request.user.id):
        return JsonResponse({
            'error': "Cette prescription n'est pas affectée à votre compte.",
        }, status=403, safe=False)
    if (session_active(request) == 'INFIRMIER' and not request.user.is_superuser):
        from .facturation import prescription_prete_pour_infirmier
        if not prescription_prete_pour_infirmier(ligne.prescription):
            return JsonResponse({'error': "Cette prescription est en attente de validation de la facturation."},
                                status=403, safe=False)

    # TRAITEMENT EXTERNE : aucun suivi infirmier (tâche 52).
    #
    # Le contrôle est posé AVANT toute écriture, et pas seulement à l'écran :
    # l'écran ne propose plus ces lignes, mais un appel direct les atteindrait.
    if not type_releve_du_suivi_infirmier(ligne.prescription):
        return JsonResponse({
            'error': "Ce traitement est externe : il ne relève pas du suivi "
                     "infirmier et ne peut pas recevoir d'administration."
        }, status=400, safe=False)

    # date
    try:
        d = date_cls.fromisoformat(_f('date'))
    except Exception:
        return JsonResponse({'error': 'Date invalide (format AAAA-MM-JJ).'}, status=400, safe=False)

    moment = _f('moment').upper()
    if moment not in _CODES:
        return JsonResponse({'error': 'Moment invalide (MATIN, MIDI ou SOIR).'}, status=400, safe=False)

    statut = _f('statut').upper()
    if statut not in _STATUTS:
        return JsonResponse({'error': 'Statut invalide.'}, status=400, safe=False)

    # RATTRAPAGE : acte posé un jour que le planning ne prévoyait pas — le plus
    # souvent après la fin de la prescription. Il est REFUSÉ et non ignoré : sans
    # ce drapeau, l'acte serait rejeté par la règle « hors durée », et
    # l'infirmière n'aurait aucun moyen de déclarer ce qu'elle a réellement fait.
    rattrapage = _f('rattrapage') in ('1', 'true', 'oui', 'on')

    motif = _f('motif')
    if statut == 'NON_EFFECTUE' and not motif:
        return JsonResponse({'error': 'Le motif est obligatoire pour un soin non effectué.'},
                            status=400, safe=False)
    # Le motif est aussi obligatoire pour un rattrapage EFFECTUÉ : c'est lui qui
    # explique, des mois plus tard, pourquoi une dose a été donnée alors que la
    # prescription ne la prévoyait plus. Sans lui, l'écart serait inexplicable.
    if rattrapage and not motif:
        return JsonResponse({'error': "Le motif est obligatoire pour un rattrapage : "
                                      "précisez pourquoi cette administration a lieu "
                                      "hors du planning prescrit."},
                            status=400, safe=False)

    # RÈGLE MÉTIER : une action de suivi ne peut exister sans observation (fiche de
    # surveillance) correspondante pour la même prescription, le même jour et le
    # même moment. Le rattrapage (observation déjà enregistrée) est donc possible,
    # et l'action est automatiquement rattachée à cette observation (pas de doublon).
    if not ligne.prescription_id:
        return JsonResponse({'error': 'Prescription introuvable pour cette ligne.'}, status=400, safe=False)

    # Contrôlé AVANT l'observation obligatoire : envoyer l'infirmière créer une
    # fiche pour un jour que la prescription ne couvre pas serait un cul-de-sac —
    # elle enregistrerait la fiche, puis se ferait refuser ici.
    # L'ÉCART AU PLANNING se mesure aux JOURS DUS, et non à la fenêtre : sur un
    # traitement « un jour sur deux », un acte posé un jour creux est déjà un
    # rattrapage, même s'il tombe dans la fenêtre prescrite.
    hors_planning = d not in ligne.jours_dus()

    if rattrapage:
        # Un rattrapage se pose AUJOURD'HUI. Le dater d'un autre jour ferait
        # mentir le journal sur le moment où le soin a réellement eu lieu — or
        # c'est précisément ce que `date_heure` existe pour dire. Les jours
        # passés déjà prévus se reprennent par la relève, sur leur propre date.
        if d != timezone.localdate():
            return JsonResponse({
                'error': "Un rattrapage s'enregistre à la date du jour. Pour un jour "
                         "passé prévu par la prescription, reprenez-le depuis la relève."
            }, status=400, safe=False)
    elif not ligne.dans_la_duree(d):
        return JsonResponse({
            'error': "Hors durée : cette date n'est plus couverte par la prescription "
                     f"(traitement de {ligne.duree_jours or 1} jour(s), jusqu'au "
                     f"{ligne.date_fin():%d/%m/%Y}). Rattrapez-la à la date du jour "
                     "si le soin a bien été donné."
        }, status=400, safe=False)

    # Observation infirmière : elle n'est plus OBLIGATOIRE avant d'administrer.
    #
    # La dépendance Administration → Observation est supprimée : ordre demandé,
    # Prescription → Traitement/administration → éventuellement Observation, et
    # non plus Prescription → Observation obligatoire → Traitement. L'infirmière
    # agit directement depuis « Suivi des traitements ».
    #
    # Ce qui est CONSERVÉ, et pas seulement par prudence :
    #
    #  * le RATTACHEMENT : si une fiche d'observation existe déjà pour cette
    #    prescription, ce jour et ce moment, l'action s'y rattache — c'est le
    #    rattrapage qui évite une fiche orpheline, et il marchait déjà ainsi ;
    #  * les observations elles-mêmes et leurs règles d'usage. Rien n'est
    #    supprimé ici : l'observation devient COMPLÉMENTAIRE.
    observation_fiche = RapportSurveillanceInfirmiere.objects.filter(
        prescription_id=ligne.prescription_id, date__date=d, moment=moment
    ).order_by('-date', '-id').first()

    # Le serveur ne l'exige plus, mais il sait toujours quelles décisions
    # appellent une surveillance : il le SIGNALE, et l'écran s'en sert pour
    # proposer la fiche. Une information, jamais une condition.
    #
    # ET SEULEMENT À LA FIN DE LA TOURNÉE (tâche 38) : la proposition ne
    # s'affiche que si PLUS AUCUN autre acte n'est attendu aujourd'hui pour cette
    # infirmière. Proposer la fiche après chaque administration harcelait
    # l'infirmière pour un geste qui se fait une fois, en fin de journée. Si des
    # actes restent, c'est qu'on n'est pas au dernier moment du jour.
    #
    # L'acte qui vient d'être enregistré compte déjà comme soldé : il ne se
    # compte donc pas lui-même dans « ce qui reste ».
    observation_conseillee = bool(
        not observation_fiche
        and _exige_observation_infirmiere(ligne)
        and not _reste_des_actes_du_jour(d, request.user, ligne, moment))

    # RÈGLE MÉTIER : un moment déjà administré ne se rejoue jamais. L'interface
    # masquait déjà les boutons, mais ce contrôle est le seul qui tienne : un
    # rechargement de page, un double-clic ou un appel direct à l'API passaient.
    # Un NON_EFFECTUE, lui, ne bloque pas — la relève doit pouvoir reprendre.
    if ligne.moment_est_effectue(d, moment):
        return JsonResponse({
            'error': "Déjà effectué : ce moment a déjà été administré, une seconde saisie "
                     "n'est pas possible. Utilisez la relève pour les moments non effectués."
        }, status=400, safe=False)

    admin, _ = AdministrationMedicament.objects.get_or_create(
        ligne=ligne, date=d, moment=moment, ordre=1)
    # L'occurrence est marquée si le jour ne faisait pas partie du planning. On
    # ne dé-marque JAMAIS : un acte reconnu comme rattrapage le reste, même si
    # la prescription est modifiée ensuite — le soin a bien eu lieu hors plan.
    if hors_planning and not admin.rattrapage:
        admin.rattrapage = True
        admin.save(update_fields=['rattrapage', 'updated_at'])

    # UN ACTE TARDIF RESTE UN ACTE — il n'est jamais refusé, mais il est MARQUÉ.
    # C'est la contrepartie exacte de la règle : on ne peut plus prétendre avoir
    # administré à l'heure prévue, mais on peut toujours administrer, et la
    # trace dit laquelle des deux choses s'est produite. `date_heure` portait
    # déjà l'instant réel de l'acte ; `hors_delai` porte le JUGEMENT, et c'est
    # lui qu'un rapport peut filtrer sans recalculer les échéances.
    # Un rattrapage est « hors délai » par nature : il a lieu après l'échéance du
    # planning, quand il n'y en avait plus. `hors_delai` reste donc le marqueur
    # unique que lisent les écrans et les rapports, et `rattrapage` en dit la
    # raison précise.
    hors_delai = admin.est_depassee() or hors_planning

    suivi = SuiviAdministration.objects.create(
        administration=admin,
        infirmiere=request.user,
        statut=statut,
        motif=motif or None,
        observation=_f('observation') or None,
        observation_fiche=observation_fiche,
        hors_delai=hors_delai,
        user_id=request.user.id,
        sirccussal=request.user.surcu or ligne.sirccussal,
    )
    return JsonResponse({
        'message': 'Suivi enregistré.',
        'id': suivi.id,
        'administration': admin.id,
        'statut': suivi.statut,
        # L'écran peut alors PROPOSER la fiche d'observation, sans que son
        # absence ait empêché l'administration.
        'observation_conseillee': observation_conseillee,
        # L'écran peut prévenir que l'acte est enregistré HORS DÉLAI — une
        # information, jamais un refus.
        'hors_delai': hors_delai,
        'rattrapage': bool(admin.rattrapage),
        'echeance': admin.echeance().strftime('%H:%M') if admin.echeance() else '',
    }, safe=False)


# ----------------------------------------------------------------------
# Calcul du suivi quotidien (P5) — source unique : données détaillées
# ----------------------------------------------------------------------
def _inf_nom(u):
    return (u.get_full_name() or u.username) if u else ''


def assurer_occurrences_ecoulees(lignes):
    """Matérialise les occurrences attendues des jours DÉJÀ ÉCOULÉS.

    POURQUOI C'EST INDISPENSABLE ICI. Une occurrence n'existe en base que si
    quelqu'un a affiché ce jour-là : `assurer_administrations_jour` la crée à la
    lecture. Un jour que PERSONNE n'a ouvert n'a donc aucune occurrence — et le
    soldage automatique des retards n'aurait rien à solder. La tournée oubliée
    resterait invisible, c'est-à-dire exactement le défaut que cette tâche
    corrige.

    Le parcours suit `jours_dus()` — la source unique — et non une plage de
    dates : sur un traitement « un jour sur deux », les jours creux n'attendent
    rien et ne doivent surtout pas produire d'occurrence, sinon le suivi
    réclamerait des prises que le médecin n'a pas prescrites.

    Deux bornes, pour ne jamais écrire au-delà du nécessaire — une occurrence
    future n'est jamais en retard, et le passé lointain n'a plus à être soldé :
    aujourd'hui, et `RETARD_MAX_JOURS` en profondeur.

    Une seule écriture groupée, `ignore_conflicts` : les occurrences déjà
    présentes (créées par une lecture précédente) sont laissées intactes, et
    leurs événements de suivi ne sont jamais touchés.
    """
    aujourdhui = timezone.localdate()
    plancher = aujourdhui - timedelta(days=RETARD_MAX_JOURS)
    a_creer = []
    for ligne in lignes:
        moments = ligne.liste_moments()
        if not moments:
            continue
        # Seuls les jours DUS, passés, et dans la fenêtre de rattrapage.
        for jour in (j for j in ligne.jours_dus() if plancher <= j <= aujourdhui):
            for moment in moments:
                a_creer.append(AdministrationMedicament(
                    ligne=ligne, date=jour, moment=moment, ordre=1,
                    user=ligne.user, sirccussal=ligne.sirccussal))
    if a_creer:
        AdministrationMedicament.objects.bulk_create(a_creer, ignore_conflicts=True)
    return len(a_creer)


def _solder_les_retards_du_perimetre(prescriptions_qs):
    """Déclare « non effectuée » toute occurrence en retard du périmètre affiché.

    D'abord on MATÉRIALISE les jours écoulés (voir `assurer_occurrences_ecoulees`),
    puis on cherche les candidates en une seule requête (occurrences passées SANS
    aucun événement) et on filtre en mémoire sur l'échéance réelle de chaque
    moment — l'échéance dépend du moment, elle ne s'exprime pas simplement en SQL
    sans dupliquer la table des horaires.

    Bornée à `date <= aujourd'hui` : une occurrence future n'est jamais en
    retard, et rien n'est écrit pour elle.
    """
    lignes = list(PrescriptionLigne.objects.filter(prescription__in=prescriptions_qs))
    if not lignes:
        return 0
    assurer_occurrences_ecoulees(lignes)
    lignes_ids = [l.id for l in lignes]
    candidates = (AdministrationMedicament.objects
                  .filter(ligne_id__in=lignes_ids, date__lte=timezone.localdate())
                  .select_related('ligne')
                  .annotate(nb_suivi=Count('suivi'))
                  .filter(nb_suivi=0))
    return basculer_administrations_depassees(candidates, journal_connu_vide=True)


# TYPES DE TRAITEMENT QUI RELÈVENT DU SUIVI INFIRMIER (tâche 52, §12).
#
# C'est le TYPE qui décide si une prescription entre dans la tournée de
# l'infirmière, et non la présence d'une infirmière affectée : une prescription
# externe ne doit pas créer de suivi parce qu'un champ a été rempli par erreur.
#
#   PREMIER_SOIN, OBSERVATION, HOSPITALISATION, AMBULATOIRE  -> suivi infirmier
#   tout le reste (EXTERNE, SEJOUR désactivé, type absent)    -> ordonnance seule
#
# Ce sont les CODES du référentiel, jamais les libellés : un renommage à l'écran
# ne doit pas éteindre la règle. Même raisonnement que pour les codes de poste.
CODES_TYPES_SUIVI_INFIRMIER = ('PREMIER_SOIN', 'OBSERVATION',
                               'HOSPITALISATION', 'AMBULATOIRE')


def code_releve_du_suivi_infirmier(type_traitement):
    """Ce TYPE de traitement relève-t-il du suivi infirmier ? (tâche 52)

    Variante pour les appelants qui n'ont que le TYPE sous la main — au moment
    où le médecin enregistre sa prescription, la ligne n'existe pas encore.
    """
    code = (type_traitement.code if type_traitement is not None else '') or ''
    return code.strip().upper() in CODES_TYPES_SUIVI_INFIRMIER


def type_releve_du_suivi_infirmier(pr):
    """Cette prescription relève-t-elle du suivi infirmier ? (tâche 52)

    Utilisée par l'ÉCRAN et par les ÉCRITURES : le backend reste la source de
    vérité, donc une requête directe ne peut pas rattacher un traitement externe
    à un suivi infirmier, même si l'écran ne le propose plus.
    """
    return code_releve_du_suivi_infirmier(pr.type_traitement if pr is not None else None)


# LA RÈGLE « INJECTIONS SEULES » A ÉTÉ RETIRÉE (règle métier du 25/09/2026).
#
# Un type « premier soin » ne montrait dans la tournée QUE ses lignes
# injectables : l'infirmière, pensait-on, n'y administre que des injections.
# Le demandeur a tranché l'inverse — POUR LES QUATRE TYPES DU SUIVI (premiers
# soins, ambulatoire, observation, hospitalisation), toutes les prescriptions
# figurent au suivi, COMPRIMÉS COMPRIS. Une ligne cachée n'est pas seulement
# invisible : elle est INADMINISTRABLE, et c'est ce qui a bloqué la production
# sur des lignes « … INJECTABLE … » dont le drapeau s'était éteint.
#
# Il n'y a donc plus de liste de codes « injections seules », ni de helper : la
# seule règle de périmètre qui subsiste est `CODES_TYPES_SUIVI_INFIRMIER`
# ci-dessus, et elle fait entrer TOUTES les lignes des types qu'elle nomme.


def _activite_ligne(pr, l):
    """Dernière ACTIVITÉ d'une ligne, et ce qui l'a produite.

    « Activité » = tout ce qui fait qu'un traitement CHANGE pour l'infirmière :
    la prescription émise, corrigée, ou affectée ; la ligne créée ou modifiée.
    Les dates héritées de `TimespantedModel` (`created_at`, `updated_at`) la
    portent — aucune colonne nouvelle n'est nécessaire, et rien n'est recopié.

    C'est la définition que demande le spec : « les prescriptions qui ont été
    affectées, créées ou mises à jour pendant la journée ».
    """
    candidats = [
        (pr.date_prescription, 'prescrite'),
        (pr.created_at, 'prescription affectée'),
        (pr.updated_at, 'prescription modifiée'),
        (l.created_at, 'ligne ajoutée'),
        (l.updated_at, 'ligne modifiée'),
    ]
    valides = [(quand, libelle) for quand, libelle in candidats if quand]
    if not valides:
        return None, ''
    return max(valides, key=lambda x: x[0])


def _libelle_jour(jour, aujourdhui):
    """« Aujourd'hui », « Hier », ou la date — comme on la lit."""
    if jour == aujourdhui:
        return "Aujourd'hui"
    if jour == aujourdhui - timedelta(days=1):
        return 'Hier'
    return jour.strftime('%d/%m/%Y')


def _sections_activite(groupes, aujourdhui):
    """Range les groupes de suivi par DATE D'ACTIVITÉ, la plus récente en tête.

    C'est la définition de « Mes traitements du jour » : la liste garde TOUT ce
    que l'infirmière suit — un traitement stable depuis cinq jours ne disparaît
    pas de sa tournée — mais ce qui a bougé aujourd'hui passe en premier, puis
    les journées précédentes, chacune sous son en-tête.

    Le spec l'exige : « les anciennes lignes doivent suivre ensuite », et « ne
    pas filtrer uniquement sur le fait que le traitement soit encore en cours ».
    Un filtre strict sur la journée aurait au contraire RETIRÉ de la tournée les
    traitements en cours non modifiés — ceux qui ont justement des prises à
    donner.
    """
    par_jour = {}
    for g in groupes:
        # Une prescription peut avoir de l'activité sur PLUSIEURS jours — une
        # ligne ajoutée hier, une autre aujourd'hui. On la range sous CHACUNE,
        # avec seulement les lignes concernées : la placer une seule fois, sous
        # sa date la plus récente, ferait disparaître l'activité d'hier.
        jours = {l['activite'].date() for l in g['lignes'] if l.get('activite')}
        for jour in sorted(jours, reverse=True):
            copie = dict(g)
            copie['lignes'] = [l for l in g['lignes']
                               if l.get('activite') and l['activite'].date() == jour]
            par_jour.setdefault(jour, []).append(copie)

    sections = []
    for jour in sorted(par_jour, reverse=True):
        gs = par_jour[jour]
        # Dans une journée, le plus récent d'abord : la tournée se lit de ce qui
        # vient de changer vers ce qui a changé plus tôt.
        gs.sort(key=lambda g: max(l['activite'] for l in g['lignes']), reverse=True)
        sections.append({'jour': jour, 'libelle': _libelle_jour(jour, aujourdhui),
                         'groupes': gs})
    return sections


def _groupes_suivi(prescriptions_qs, date_jour, seulement_attendus=False, ecrire=True,
                   actifs_seulement=False):
    """Construit les groupes patient → lignes pour une date donnée.

    UNE SEULE construction pour les deux onglets : la liste principale (toutes
    les prescriptions de l'infirmière) et la liste du jour n'ont pas à diverger
    dans leur contenu ni dans leurs clés — le gabarit les rend avec le même
    bloc. Sans cela, corriger un affichage d'un côté le laissait faux de
    l'autre.

    `actifs_seulement` : ne garder que les lignes encore ACTIVES
    (`PrescriptionLigne.est_active`). C'est la séparation que demande la tâche 55
    entre la vue de travail et l'historique — et elle s'applique à la LIGNE, pas
    au groupe : une prescription dont une seule ligne vit encore doit s'afficher
    avec cette ligne-là, et non disparaître entièrement.

    À NE PAS CONFONDRE avec `seulement_attendus`, qui répond à une autre
    question : « cette ligne attend-elle un acte LE JOUR AFFICHÉ ? ». Un jour
    creux d'un traitement « un jour sur deux » est actif sans être attendu ; une
    ligne terminée n'est ni l'un ni l'autre. Les deux filtres se composent en ET
    si on les demande ensemble.

    (À noter : plus aucun appelant ne passe `seulement_attendus=True` depuis que
    la tournée est découpée par `_sections_activite`. Le paramètre est conservé —
    il n'est pas faux, seulement inutilisé.)

    `ecrire=False` : mode LECTURE SEULE, transmis tel quel à `ligne_etat_jour`.
    L'écran du médecin s'en sert pour consulter sans rien matérialiser.
    """
    groupes = []
    for pr in prescriptions_qs.order_by('-date_prescription'):
        lignes = []
        # TOUTES LES LIGNES DES TYPES DU SUIVI, sans exception de mode
        # d'administration : un comprimé se suit comme une injection (règle du
        # 25/09/2026). Le filtre « injections seules » qui écartait les autres
        # lignes d'un « premier soin » est retiré — il les rendait invisibles ET
        # inadministrables.
        for l in pr.lignes.all():
            # ACTIF SEULEMENT (tâche 55). Le test est posé AVANT
            # `ligne_etat_jour` : inutile de calculer — et, en écriture, de
            # matérialiser — l'état d'une ligne qu'on ne rend pas. Rien n'est
            # perdu pour autant : les occurrences du périmètre sont créées et
            # soldées par `_solder_les_retards_du_perimetre`, appelé avant cet
            # écran, et l'onglet d'historique, lui, ne filtre rien.
            if actifs_seulement and not l.est_active():
                continue
            if seulement_attendus:
                if date_jour not in l.jours_dus():
                    continue
            etat = ligne_etat_jour(l, date_jour, ecrire=ecrire)
            activite, activite_libelle = _activite_ligne(pr, l)
            lignes.append({
                'ligne': l,
                'medicament': l.medicament or '',
                'posologie': l.posologie or '',
                'quantite': l.quantite or '',
                # MODE D'ADMINISTRATION (tâche 52) : la ligne est-elle une
                # INJECTION ? L'information vient de la PRESCRIPTION — le suivi
                # ne la devine pas, et ne marque jamais une injection lui-même.
                'injectable': bool(l.injectable),
                'moments': etat['moments'],
                'progression': etat['progression'],          # avancement de la JOURNÉE
                'progression_traitement': l.progression,     # avancement sur la DURÉE prescrite
                'suivi_jours': etat['suivi_jours'],          # jours restants + statut
                'effectue': etat['effectue'],
                'prevu': etat['prevu'],
                'non_effectue': etat['non_effectue'],
                'en_attente': etat['en_attente'],
                'etat': etat['etat'],
                'date': etat['date'],
                # DATE, HEURE ET RANG DANS LE TRAITEMENT — affichés au-dessus du
                # nom du médicament. `jour_courant` est le rang CALENDAIRE
                # (« Jour 3 / 4 »), distinct des journées déjà soldées.
                'prescrite_le': (pr.date_prescription.strftime('%d/%m/%Y')
                                 if pr.date_prescription else ''),
                'prescrite_a': (timezone.localtime(pr.date_prescription).strftime('%H:%M')
                                if pr.date_prescription else ''),
                'jour_courant': l.jour_courant(date_jour),
                # ACTIVITÉ de la ligne : instant et nature. Portée par TOUS les
                # groupes, y compris l'historique, qui s'en sert pour dater ce
                # qu'il montre.
                'activite': activite,
                'activite_libelle': activite_libelle,
                'activite_heure': (timezone.localtime(activite).strftime('%H:%M')
                                   if activite else ''),
            })
        # Un filtre qui a écarté TOUTES les lignes écarte la prescription : on ne
        # laisse pas une carte vide dans la tournée.
        #
        # La garde porte sur les SEULS filtres, et non sur `not lignes` : une
        # prescription réellement SANS ligne doit continuer de s'afficher dans
        # l'historique (« prescription sans ligne »), sinon on confondrait une
        # prescription vide avec une prescription filtrée.
        if (seulement_attendus or actifs_seulement) and not lignes:
            continue
        # (Le garde-fou « carte vide » du filtre par injections a disparu avec
        # lui : plus aucune ligne n'est écartée d'après son mode d'administration.)
        patient = pr.consultation.patient if pr.consultation else None
        groupes.append({
            'prescription': pr,
            # L'IDENTITÉ du patient, et pas seulement son nom : c'est elle qui
            # permet de regrouper ses prescriptions sous une carte unique
            # (tâche 53, §8). Deux homonymes ne se confondent donc pas.
            'patient_id': patient.pk if patient else None,
            'patient': patient.nom if patient else '—',
            'service': (patient.service_soin.designation if patient and patient.service_soin else '—'),
            'medecin': (pr.consultation.medecin.Nom) if pr.consultation and pr.consultation.medecin else '—',
            # Les clés d'API gardent leur nom : les gabarits du suivi s'en servent
            # telles quelles pour le badge et la couleur.
            'type_traitement': str(pr.type_traitement) if pr.type_traitement else '',
            'type_traitement_code': (pr.type_traitement.code if pr.type_traitement else ''),
            # La COULEUR du badge suit l'exigence d'emplacement du type, et non
            # le libellé « SEJOUR » : un type ajouté au référentiel sera coloré
            # correctement sans qu'on touche au gabarit.
            'type_traitement_exige_emplacement': bool(
                pr.type_traitement and pr.type_traitement.exige_emplacement),
            'lignes': lignes,
        })
    return groupes


def rapports_visibles(user):
    """Les rapports de prise en charge que CET utilisateur peut voir.

    SOURCE UNIQUE DU DROIT. Deux écrans affichent le même tableau — la page
    « Rapports infirmiers » et l'onglet « Rapport des prises en charge » de
    l'écran médecin — et seule la PORTÉE change selon qui regarde. Écrire le
    filtre deux fois garantirait qu'ils divergent : un rapport visible d'un côté
    disparaîtrait de l'autre, sans que rien ne le signale.

    Les droits, par rôle :

      * SUPERUTILISATEUR — tous les rapports, sans cloisonnement. C'est le
        recours administratif, comme partout ailleurs dans le projet ;

      * MÉDECIN — les rapports des consultations dont il est le MÉDECIN DE
        RÉFÉRENCE (dernier passage portant un médecin), soit exactement le
        périmètre de son espace de travail. Un confrère reprend un patient, les
        rapports suivent le patient ;

      * INFIRMIÈRE (et tout autre poste) — TOUS les rapports de SA SUCCURSALE,
        quel que soit leur auteur (tâche 116, §2). Une structure de salle
        travaille en équipe : une collègue doit pouvoir relire ce qu'une autre a
        consigné pendant sa garde. Les rapports des autres structures restent
        invisibles.

        SANS SUCCURSALE, LA LISTE EST VIDE. L'ancienne règle se limitait aux
        rapports de la personne connectée, puis filtrait par société SI elle en
        avait une — un compte sans succursale voyait donc toute la société. Ce
        n'est pas un périmètre, c'est un élargissement silencieux : on ne rend
        rien plutôt que de rendre trop.

    Le rapport est atteint par DEUX chemins, et on accepte les deux : le lien
    direct `consultation` (les fiches récentes) et, pour les plus anciennes, la
    prescription. N'en garder qu'un ferait disparaître des fiches historiques.
    """
    qs = RapportSurveillanceInfirmiere.objects.select_related(
        'patient', 'infirmiere', 'prescription', 'prescription__medecin',
        'prescription__emplacement').order_by('-date')

    if user.is_superuser:
        return qs

    doc = Medecin.objects.filter(user_id=user.id).first()
    if doc is not None:
        perimetre = Subquery(consultations_du_medecin(doc.id))
        return qs.filter(Q(consultation_id__in=perimetre)
                         | Q(prescription__consultation_id__in=perimetre))

    # TOUTE LA SUCCURSALE, QUEL QUE SOIT L'AUTEUR (tâche 116, §2).
    #
    # La liste ne se limite plus aux rapports de l'infirmière connectée : une
    # structure de salle travaille en équipe, et une collègue doit pouvoir relire
    # ce qu'une autre a consigné pendant sa garde — sans quoi le dossier d'un
    # patient dépendrait de QUI était de service.
    #
    # LE PÉRIMÈTRE RESTE LA SUCCURSALE : les rapports d'une autre structure ne
    # sont jamais visibles. C'était déjà la seconde condition ; c'est désormais
    # la seule, et elle suffit.
    if getattr(user, 'surcu', None):
        return qs.filter(sirccussal=user.surcu)

    # SANS SUCCURSALE, AUCUN PÉRIMÈTRE N'EST DÉFINI — ET ON N'ÉLARGIT PAS EN
    # SILENCE. L'ancienne condition laissait alors passer TOUS les rapports de la
    # société. Une liste vide dit la vérité : ce compte n'est rattaché à aucune
    # structure de salle, il n'a donc pas de rapports d'équipe à consulter.
    return qs.none()


def _groupes_par_patient(groupes):
    """Ré-indexe les groupes de suivi PAR PATIENT (tâche 53, §8 et §9).

    `_groupes_suivi` rend UNE ENTRÉE PAR PRESCRIPTION. Un patient suivi pour
    deux traitements obtenait donc deux cartes portant le même nom, sans que
    rien ne dise que c'était la même personne — et sur une tournée chargée, ses
    lignes se retrouvaient dispersées parmi celles des autres.

    On ne reconstruit RIEN ici : les lignes, leurs moments, leurs états et leurs
    progressions sont déjà calculés par `_groupes_suivi` et `ligne_etat_jour`.
    On les range simplement sous une carte unique par patient. Aucune règle
    métier ne vit dans cette fonction, donc rien ne peut diverger du suivi
    infirmier.

    Le regroupement se fait sur l'IDENTIFIANT du patient, jamais sur son nom :
    deux homonymes restent deux cartes.
    """
    par_patient = {}
    for g in groupes:
        # `patient_id` vaut None pour une prescription sans consultation : ces
        # lignes ne désignent personne, on les laisse ensemble sous une carte
        # « sans patient » plutôt que de les faire disparaître.
        cle = g.get('patient_id') or 0
        entree = par_patient.get(cle)
        if entree is None:
            entree = {
                'patient_id': g.get('patient_id'),
                'patient': g.get('patient') or '—',
                'service': g.get('service') or '—',
                'prescriptions': [],
            }
            par_patient[cle] = entree
        entree['prescriptions'].append(g)

    for entree in par_patient.values():
        entree['nb_prescriptions'] = len(entree['prescriptions'])
        entree['nb_lignes'] = sum(len(p['lignes']) for p in entree['prescriptions'])
    return list(par_patient.values())


def ligne_etat_jour(ligne, date_jour, ecrire=True):
    """État réel d'une ligne de traitement pour une date donnée.

    Retourne le détail par moment + les compteurs :
    prevu / effectue / non_effectue / en_attente / progression / etat_journalier.
    Ne supprime jamais l'historique ; le lendemain génère de nouvelles
    administrations (l'historique des jours précédents reste intact).

    `ecrire=False` : MODE LECTURE SEULE (tâche 53, §5). L'écran du médecin ne
    doit RIEN écrire en base — ni matérialiser les occurrences du jour, ni
    solder les retards ; consulter un dossier n'est pas un acte médical. L'état
    affiché reste néanmoins IDENTIQUE : une occurrence absente dont l'échéance
    est passée est présentée comme « non effectuée — Date dépassée », exactement
    ce que le soldage automatique aurait écrit. C'est la même règle, calculée
    sans être persistée.
    """
    if ecrire:
        # Les occurrences du jour, avec leur journal PRÉCHARGÉ : le basculement
        # automatique ci-dessous et l'affichage des statuts lisent le journal en
        # mémoire. Sans ce `prefetch`, chaque occurrence interrogeait la base deux
        # fois — une pour le dernier événement, une pour son décompte.
        du_jour = list(AdministrationMedicament.objects
                       .filter(id__in=[a.id for a in assurer_administrations_jour(ligne, date_jour)])
                       .prefetch_related('suivi__infirmiere'))
        # Toute occurrence sans acte dont l'échéance est passée est déclarée « non
        # effectuée » MAINTENANT (une seule fois, cf. la fonction).
        bascules = basculer_administrations_depassees(du_jour)
        if bascules:
            # Les événements viennent d'être ÉCRITS APRÈS le prefetch : le cache
            # de `a.suivi` ne les contient donc pas. Sans cette relecture, le
            # motif « Date dépassée » manquerait à l'affichage pour ces
            # occurrences-là — l'écran montrerait « non effectué » sans dire
            # pourquoi, et n'afficherait pas « Hors délai », alors que la base
            # dit le contraire. Le défaut ne durait qu'un affichage (le suivant
            # relisait un prefetch frais), ce qui le rendait difficile à croire.
            # On ne relit QUE s'il y a eu écriture.
            du_jour = list(AdministrationMedicament.objects
                           .filter(id__in=[a.id for a in du_jour])
                           .prefetch_related('suivi__infirmiere'))
    else:
        # On lit ce qui EXISTE, sans rien créer.
        du_jour = list(AdministrationMedicament.objects
                       .filter(ligne=ligne, date=date_jour)
                       .prefetch_related('suivi__infirmiere'))

    administrations = {a.moment: a for a in du_jour}


    # CE QUI EST ATTENDU ce jour-là. Un jour creux d'un traitement « un jour sur
    # deux » n'attend rien : ses moments ne doivent donc pas apparaître comme
    # « en attente », sinon l'écran réclamerait une prise qui n'existe pas. Ce
    # sont les JOURS DUS qui le disent, jamais un écart de dates.
    attendus = ligne.liste_moments() if date_jour in ligne.jours_dus() else []

    # ------------------------------------------------------------------
    # TRAITEMENT TERMINÉ : ON MONTRE SON DERNIER ÉTAT RÉEL.
    #
    # Une ligne qui n'attend plus AUCUN acte n'a rien à faire aujourd'hui. La
    # présenter comme « à rattraper » ferait croire à un soin en attente alors
    # que le traitement est fini — et une reprise faite hier resterait
    # INVISIBLE dans la vue du jour, qui est celle qu'on ouvre par défaut.
    #
    # On affiche donc, pour chaque moment, sa DERNIÈRE OCCURRENCE RÉELLE, quelle
    # que soit sa date : c'est le résultat du traitement. Les boutons de reprise
    # disparaissent — il n'y a plus rien à reprendre.
    #
    # Ce cas ne se produit que sur un jour NON PRÉVU : sur un jour du planning,
    # les occurrences du jour existent et l'affichage habituel s'applique.
    # ------------------------------------------------------------------
    etat_final = bool(not attendus and not administrations
                      and ligne.suivi_jours().get('statut') == 'TERMINE')
    dernieres = {}
    if etat_final:
        for a in (ligne.administrations
                  .prefetch_related('suivi__infirmiere')
                  .order_by('date', 'moment', 'ordre')):
            # Tri CROISSANT : la dernière affectation est bien la plus récente.
            dernieres[a.moment] = a

    # RATTRAPAGE : le jour affiché n'est pas prévu par le plan, mais la ligne
    # définit des prises. L'écran propose alors ces moments, marqués « hors
    # planning » — c'est ce qui permet d'administrer une dose d'une prescription
    # terminée, ou une prise un jour creux, sans jamais la faire passer pour une
    # prise due.
    #
    # On ne le propose pas si un acte a déjà été posé ce jour-là : les moments
    # apparaissent alors d'eux-mêmes, avec leur état réel.
    moments_hors_planning = (ligne.liste_moments()
                             if not attendus and not administrations and not etat_final
                             else [])
    # Un acte HORS PLANNING reste affiché — il a eu lieu, on ne le cache pas —
    # même si aucun moment n'était dû ce jour-là.
    codes_a_voir = [c for c, _ in MOMENTS_ADMINISTRATION
                    if c in attendus or c in administrations or c in moments_hors_planning
                    or c in dernieres]

    detail = []
    effectue = non_effectue = en_attente = 0

    for code, libelle in MOMENTS_ADMINISTRATION:
        if code not in codes_a_voir:
            continue
        a = administrations.get(code) or dernieres.get(code)
        statut = a.statut_courant if a else 'EN_ATTENTE'
        # `suivi` est ordonné du plus récent au plus ancien (Meta) et préchargé :
        # le premier élément est donc le dernier événement, sans requête.
        journal = list(a.suivi.all()) if a else []
        dernier = journal[0] if journal else None
        # LECTURE SEULE : le soldage automatique n'a pas tourné, on le SIMULE.
        #
        # Sans cela, un soin dont l'échéance est passée s'afficherait « en
        # attente » chez le médecin alors qu'il est « hors délai » chez
        # l'infirmière — deux écrans, deux vérités sur le même soin. La règle est
        # la même (`echeance_moment`), elle n'est simplement pas persistée.
        echeance = echeance_moment(code, date_jour)
        constat_auto = bool(not ecrire and a is None and code in attendus
                            and echeance is not None and timezone.now() >= echeance)
        if constat_auto:
            statut = 'NON_EFFECTUE'
        # Les compteurs ne portent que sur les moments ATTENDUS aujourd'hui : un
        # acte hors planning s'affiche, mais il ne fait pas partie du plan du
        # jour, et le compter fausserait l'avancement (2 actes comptés pour 1
        # moment prévu).
        attendu = code in attendus
        if attendu:
            if statut == 'EFFECTUE':
                effectue += 1
            elif statut == 'NON_EFFECTUE':
                non_effectue += 1
            else:
                en_attente += 1
        detail.append({
            'moment': code,
            'libelle': libelle,
            'statut': statut,
            # Hors planning : l'écran le signale comme tel plutôt que de le
            # faire passer pour une prise due, et c'est ce drapeau qui fait
            # proposer un RATTRAPAGE (motif obligatoire) au lieu d'un acte
            # ordinaire.
            'attendu': attendu,
            'hors_planning': not attendu,
            # Échéance : l'écran s'en sert pour expliquer l'état, et pour
            # distinguer un acte fait à l'heure d'un acte fait en retard.
            'depassee': a.est_depassee() if a else constat_auto,
            # Hors délai : soit le journal le dit, soit c'est le constat calculé
            # en lecture seule (aucune ligne écrite, le soin est manqué pareil).
            'hors_delai': bool(dernier.hors_delai) if dernier else constat_auto,
            # REPRISE : cet acte a-t-il été posé HORS du créneau prévu ?
            #
            # Deux marques le disent, et elles ne couvrent pas les mêmes cas :
            #   * `rattrapage` — l'occurrence n'était pas au planning
            #     (prescription terminée, jour creux d'un traitement à intervalle) ;
            #   * `hors_delai` — l'acte a été posé APRÈS l'échéance du moment.
            #
            # Une reprise faite depuis la relève garde la DATE D'ORIGINE : le jour
            # est donc bien au planning, `rattrapage` reste faux, et seul
            # `hors_delai` témoigne que le soin a été rattrapé plus tard. Sans lui,
            # l'écran présenterait un rattrapage comme un acte à l'heure.
            'rattrapage': bool(a.rattrapage) if a else False,
            # ÉTAT FINAL : le traitement n'attend plus rien, et ce moment
            # montre son RÉSULTAT — pas une action à faire. L'écran masque
            # alors les boutons de reprise, et la date affichée est celle
            # de l'acte, non celle de la journée consultée.
            'etat_final': etat_final,
            # REPRISE EFFECTUÉE : cet acte a-t-il été DÉCLARÉ non effectué avant
            # d'être finalement fait ? C'est exactement ce que fait la relève.
            #
            # Le journal de l'occurrence le dit sans qu'aucun champ nouveau soit
            # nécessaire : un NON_EFFECTUE suivi d'un EFFECTUE EST une reprise.
            # Le drapeau sert à l'écrire noir sur blanc — sans lui, un soin
            # rattrapé le lendemain se lirait comme un soin fait à l'heure.
            'reprise': bool(statut == 'EFFECTUE'
                            and any(s.statut == 'NON_EFFECTUE' for s in journal[1:])),
            'echeance': (echeance.strftime('%H:%M') if echeance else ''),
            'effectue_par': _inf_nom(dernier.infirmiere) if dernier else '',
            'date_heure': dernier.date_heure.strftime('%d/%m/%Y %H:%M') if dernier and dernier.date_heure else '',
            # Le motif du constat automatique est le MÊME libellé que celui
            # qu'écrit le soldage (`MOTIF_DEPASSEE`) : le gabarit reconnaît
            # « Date dépassée » pour afficher « Hors délai », et les deux écrans
            # doivent donc dire exactement la même chose.
            'motif': (MOTIF_DEPASSEE if constat_auto
                      else (dernier.motif or '' if dernier else '')),
            'observation': dernier.observation or '' if dernier else '',
            'nb_events': len(journal),
        })

    # `prevu` = ce qui était ATTENDU, et non ce qui est affiché : un jour creux
    # affiche zéro acte attendu (« aucun moment prévu »), un acte hors planning
    # ne l'augmente pas.
    prevu = len(attendus)
    progression = f"{effectue} / {prevu}" if prevu else '0 / 0'
    if en_attente == 0 and prevu > 0:
        etat = 'COMPLET' if non_effectue == 0 else 'INCOMPLET'
    elif effectue == 0 and non_effectue == 0:
        etat = 'EN_ATTENTE'
    else:
        etat = 'EN_COURS'
    if etat == 'COMPLET':
        finalise = True
    elif etat == 'INCOMPLET':
        finalise = True
    else:
        finalise = False

    return {
        'ligne_id': ligne.id,
        'date': date_jour.isoformat(),
        'moments': detail,
        'prevu': prevu,
        'effectue': effectue,
        'non_effectue': non_effectue,
        'en_attente': en_attente,
        'progression': progression,
        'etat': etat,
        'finalise': finalise,
        # Jours restants + statut du traitement (calcul backend, cf. modèle).
        'suivi_jours': ligne.suivi_jours(),
    }


# ----------------------------------------------------------------------
# Vue agrégée Matin / Midi / Soir (P6) — calculée depuis les données
# détaillées (source unique = ligne_etat_jour).
# ----------------------------------------------------------------------
def vue_jour_moments(date_jour, lignes_qs=None, ecrire=True, actifs_seulement=False):
    """Agrège les administrations prévues à une date par moment.

    Retourne, pour chaque moment présent : prévu / effectué / non effectué /
    en attente / progression / état, + la liste des lignes concernées.
    `lignes_qs` permet de restreindre (ex. aux prescriptions d'un médecin).
    `ecrire=False` : mode lecture seule, transmis à `ligne_etat_jour`.
    `actifs_seulement` : ne compter que les lignes encore actives (tâche 55) —
    une prescription arrivée à son terme n'a plus rien à faire dans l'état de la
    journée.
    """
    _LAB = dict(MOMENTS_ADMINISTRATION)
    agg = {code: {'moment': code, 'libelle': _LAB[code], 'prevu': 0, 'effectue': 0,
                  'non_effectue': 0, 'en_attente': 0, 'lignes': []}
           for code, _ in MOMENTS_ADMINISTRATION}

    if lignes_qs is not None:
        lignes = lignes_qs.select_related(
            'prescription', 'prescription__consultation',
            'prescription__consultation__patient')
    else:
        lignes = PrescriptionLigne.objects.select_related(
            'prescription', 'prescription__consultation',
            'prescription__consultation__patient').all()
    for l in lignes:
        if actifs_seulement and not l.est_active():
            continue
        etat = ligne_etat_jour(l, date_jour, ecrire=ecrire)
        for d in etat['moments']:
            # SEULS LES MOMENTS ATTENDUS COMPTENT (tâche 55). `ligne_etat_jour`
            # affiche aussi des moments HORS PLANNING (une prise proposée, pas
            # due) et l'ÉTAT FINAL d'un traitement terminé (les dernières
            # occurrences réelles, à d'autres dates). Ni les uns ni les autres ne
            # sont des actes DE CETTE JOURNÉE : les compter faisait diverger
            # « Prévu » de la somme des lignes, gonflait « En attente » alors
            # qu'aucune prise n'était due, et faussait le pourcentage.
            #
            # Le drapeau `attendu` est calculé par la source de vérité
            # (`ligne_etat_jour`) et déjà transmis : l'agrégat s'y range, il ne
            # réécrit pas la règle.
            if not d['attendu']:
                continue
            a = agg[d['moment']]
            a['prevu'] += 1
            if d['statut'] == 'EFFECTUE':
                a['effectue'] += 1
            elif d['statut'] == 'NON_EFFECTUE':
                a['non_effectue'] += 1
            else:
                a['en_attente'] += 1
            a['lignes'].append({
                'ligne_id': l.id,
                'medicament': l.medicament or '',
                'patient': (l.prescription.consultation.patient.nom
                            if l.prescription and l.prescription.consultation and l.prescription.consultation.patient else ''),
                'statut': d['statut'],
                'effectue_par': d.get('effectue_par', ''),
                'motif': d.get('motif', ''),
            })

    result = []
    for code, a in agg.items():
        if a['prevu'] == 0:
            continue
        pct = round((a['effectue'] / a['prevu']) * 100) if a['prevu'] else 0
        if a['en_attente'] == 0:
            etat = 'COMPLET' if a['non_effectue'] == 0 else 'INCOMPLET'
        elif a['effectue'] == 0 and a['non_effectue'] == 0:
            etat = 'EN_ATTENTE'
        else:
            etat = 'EN_COURS'
        a['progression'] = f"{a['effectue']} / {a['prevu']}"
        a['pct'] = pct
        a['etat'] = etat
        result.append(a)
    # ordre canonique MATIN, MIDI, SOIR
    result.sort(key=lambda x: list(dict(MOMENTS_ADMINISTRATION).keys()).index(x['moment']))
    return result


@login_required
def vue_suivi_jour(request):
    """GET ?date=AAAA-MM-JJ -> état agrégé de la journée (Matin/Midi/Soir)."""
    raw_date = (request.GET.get('date') or '').strip()
    try:
        d = date_cls.fromisoformat(raw_date) if raw_date else timezone.localdate()
    except Exception:
        return JsonResponse({'error': 'Date invalide (AAAA-MM-JJ).'}, status=400, safe=False)
    return JsonResponse({'date': d.isoformat(), 'moments': vue_jour_moments(d)}, safe=False)


# ----------------------------------------------------------------------
# Page infirmière : suivi visuel des traitements du jour (P7)
# ----------------------------------------------------------------------
@login_required
def suivi_traitements_page(request):
    """Écran infirmière : lignes de ses prescriptions + état du jour choisi.

    Backend filtré : l'infirmière ne voit que SES prescriptions (ou toutes si
    superuser). La date est choisie (défaut : aujourd'hui).
    """
    from .models import PrescriptionMedicale

    raw_date = (request.GET.get('date') or '').strip()
    try:
        d = date_cls.fromisoformat(raw_date) if raw_date else timezone.localdate()
    except Exception:
        d = timezone.localdate()

    qs = PrescriptionMedicale.objects.select_related(
        'consultation', 'consultation__patient',
        'consultation__patient__service_soin', 'consultation__medecin',
        'infirmiere').prefetch_related(
            # `emballage` (forme / unité) est lu pour CHAQUE ligne du groupe :
            # sans ce `select_related` dans le prefetch, chaque ligne coûterait
            # une requête supplémentaire.
            Prefetch('lignes',
                     queryset=PrescriptionLigne.objects.select_related('emballage')),
            'delegations')
    if not request.user.is_superuser:
        # L'ÉCRAN DE TRAVAIL reste personnel : il porte les actions
        # d'administration. La consultation collective des prescriptions est
        # offerte par les listes de lecture (`_prescriptions_du_poste`) et les
        # historiques, sans élargir les droits d'écriture.
        qs = qs.filter(infirmiere_id=request.user.id)
        from .facturation import filtrer_prescriptions_prete_infirmier
        qs = filtrer_prescriptions_prete_infirmier(qs)
    # SEULS LES TYPES À SUIVI INFIRMIER ENTRENT DANS LA TOURNÉE (tâche 52).
    # Un traitement externe n'a ni moment ni administration : le faire figurer
    # ici réclamerait des soins qui n'existent pas.
    qs = qs.filter(type_traitement__code__in=CODES_TYPES_SUIVI_INFIRMIER)

    # SOLDAGE DES RETARDS, une fois pour tout l'écran : toute occurrence du
    # périmètre dont l'échéance est passée et que personne n'a servie est
    # déclarée « non effectuée — Date dépassée ». On balaie L'ENSEMBLE et non le
    # seul jour affiché : sinon une tournée oubliée il y a trois jours resterait
    # « en attente » tant que personne n'ouvre cette date-là, et l'onglet de
    # relève ne la signalerait jamais.
    _solder_les_retards_du_perimetre(qs)

    # ONGLET « MES TRAITEMENTS — HISTORIQUE » — L'ENSEMBLE, SANS FILTRE (tâche 55).
    #
    # C'est la vue de référence : elle garde TOUTES les lignes de TOUTES les
    # prescriptions du périmètre, actives comme terminées, et c'est elle qui
    # porte les statuts déjà enregistrés — effectué, non effectué, hors délai,
    # repris avec motif. `_groupes_suivi` ordonne par `-date_prescription` : le
    # plus récent est donc en tête, comme le demande la chronologie.
    #
    # Aucune ligne n'est perdue du fait de la séparation actif / historique :
    # ce qui quitte la vue active est ICI.
    #
    # NOTA — cette passe garde `ecrire=True` À DESSEIN : elle appelle
    # `assurer_administrations_jour` et `basculer_administrations_depassees` sur
    # toutes les lignes, donc la matérialisation des occurrences ne change pas
    # d'un iota par rapport à avant la tâche 55.
    groupes = _groupes_suivi(qs, d)
    aujourdhui = timezone.localdate()    # ONGLET « MES TRAITEMENTS DU JOUR » — RANGÉ PAR ACTIVITÉ, ET FILTRÉ SUR L'ACTIF.
    #
    # TÂCHE 55 — CE CONTRÔLE A CHANGÉ DE SENS, et il faut le dire, parce que la
    # tâche 48 avait exigé l'inverse.
    #
    # La tâche 48 demandait de ne PAS filtrer sur la durée, pour qu'un traitement
    # en cours mais inchangé depuis cinq jours ne disparaisse pas de la tournée
    # (ses prises restent à donner) et que les anciennes lignes suivent, chacune
    # sous sa journée d'activité. C'est TOUJOURS VRAI — le découpage par
    # `_sections_activite` est conservé tel quel.
    #
    # Ce que la tâche 55 ajoute est différent : une prescription ALLÉE À SON TERME
    # n'a plus rien à faire dans la vue de travail. Elle n'attend plus aucun acte,
    # ses boutons de reprise n'ont plus d'objet, et sa présence noyait la tournée
    # réelle — 33 des 38 lignes du périmètre sur les données de production. Elle
    # quitte donc l'onglet du jour, et reste entière dans l'historique ci-dessus
    # ET dans la relève.
    #
    # CONSÉQUENCE À CONNAÎTRE : quand l'échéance d'un moment passe, le soldage
    # écrit « non effectué », la journée se finalise, la ligne devient terminée et
    # QUITTE cette vue avec ses boutons. La reprise d'un soin du jour se fait donc
    # depuis l'onglet « Relève », qui liste exactement ces occurrences et n'est pas
    # filtré. Aucune fonction n'est perdue ; le chemin change.
    #
    # L'ÉTAT se calcule sur AUJOURD'HUI : c'est la tournée du jour qu'on prépare,
    # même si l'activité affichée remonte à la semaine dernière.
    #
    # L'ORDRE COMPTE : le soldage des retards (`_solder_les_retards_du_perimetre`,
    # plus haut) précède ce filtre — sans quoi une ligne dont la dernière journée
    # vient d'être soldée serait encore vue « en cours » ici.
    # TÂCHE 130 — LE JOUR AFFICHÉ EST CELUI D'AUJOURD'HUI (cas par défaut) :
    # `_groupes_suivi` vient déjà de calculer l'état de TOUTES les lignes pour
    # cette date. Le rappeler pour ne garder que les actives refaisait tout le
    # travail — une requête (et parfois des écritures) par ligne. On réutilise
    # les groupes obtenus et on filtre les lignes actives en mémoire.
    #
    # Si l'utilisateur consulte une AUTRE date, les deux états sont différents :
    # le second appel reste nécessaire.
    if d == aujourdhui:
        groupes_actifs = []
        for groupe in groupes:
            actives = [l for l in groupe['lignes']
                       if l['ligne'].est_active()]
            if actives:
                copie = dict(groupe)
                copie['lignes'] = actives
                groupes_actifs.append(copie)
        sections_jour = _sections_activite(groupes_actifs, aujourdhui)
    else:
        sections_jour = _sections_activite(
            _groupes_suivi(qs, aujourdhui, actifs_seulement=True), aujourdhui)
    total_lignes_jour = sum(len(g['lignes']) for s in sections_jour for g in s['groupes'])

    # --- Relève : TOUTES les administrations non effectuées, toutes dates ---
    #
    # Elle était limitée au jour affiché : un oubli d'avant-hier n'apparaissait
    # que si l'on pensait à sélectionner cette date-là. Rien ne le rappelait, et
    # la tournée chargée l'oubliait définitivement. Elle couvre désormais tout le
    # passé, du plus récent au plus ancien.
    #
    # Deux bornes, parce qu'une liste sans fin ne se lit pas : la profondeur de
    # rattrapage (`RETARD_MAX_JOURS`, la même que le soldage automatique) et rien
    # après aujourd'hui — une occurrence future n'est pas « à reprendre ».
    #
    # Le PÉRIMÈTRE ne change pas : toute infirmière (rôle) peut voir et reprendre
    # ces soins, et chaque intervention ajoute un événement sans écraser
    # l'historique. C'est ce qui fait fonctionner la relève entre collègues.
    _LAB = dict(MOMENTS_ADMINISTRATION)
    debut_relance = timezone.localdate() - timedelta(days=RETARD_MAX_JOURS)
    relances = []
    # CLOISONNEMENT PAR SOCIÉTÉ, qui manquait : la requête ne filtrait QUE sur
    # les dates. Cette liste affiche des noms de patients et des traitements ;
    # une infirmière y voyait donc les soins non effectués de TOUTES les
    # sociétés. On lit la société sur la PRESCRIPTION — une occurrence peut
    # n'avoir aucune société (données antérieures au rattachement), et on la
    # TOLÈRE plutôt que de la faire disparaître : même règle que
    # `_refus_si_hors_societe`.
    #
    # Le périmètre ENTRE INFIRMIÈRES d'une même société, lui, est un choix
    # assumé et documenté plus haut : c'est une liste de relève, faite pour
    # qu'une collègue reprenne un soin oublié.
    from parametrage.models import succursales_accessibles
    societes = list(succursales_accessibles(request.user).values_list('pk', flat=True))
    for a in (AdministrationMedicament.objects
              .filter(date__gte=debut_relance, date__lte=timezone.localdate())
              .filter(Q(ligne__prescription__sirccussal__in=societes)
                      | Q(ligne__prescription__sirccussal__isnull=True)
                      | Q(ligne__prescription__isnull=True))
              .select_related('ligne', 'ligne__prescription',
                              'ligne__prescription__consultation',
                              'ligne__prescription__consultation__patient')
              .order_by('-date', 'moment', 'id')):
        if a.statut_courant != 'NON_EFFECTUE':
            continue
        # PLUS DE FILTRE PAR MODE D'ADMINISTRATION ICI NON PLUS (règle du
        # 25/09/2026) : la relève couvre tous les soins non effectués, quelle que
        # soit la forme galénique. La seule règle qui subsiste est celle du TYPE,
        # appliquée à la requête (un traitement externe n'a pas de tournée).
        dernier = a.suivi.select_related('infirmiere').order_by('-date_heure', '-id').first()
        p = (a.ligne.prescription.consultation.patient
             if a.ligne and a.ligne.prescription and a.ligne.prescription.consultation else None)
        relances.append({
            'ligne_id': a.ligne_id,
            'patient': p.nom if p else '—',
            'medicament': a.ligne.medicament or '',
            'moment': _LAB.get(a.moment, a.moment),
            'moment_code': a.moment,
            # La DATE DE L'OCCURRENCE, et non celle affichée : la relève couvre
            # désormais tout le passé, donc chaque ligne doit dire de quel jour
            # elle parle — et c'est cette date-là qui part au serveur quand on la
            # reprend, jamais la date affichée par l'écran.
            'date': a.date.isoformat(),
            'date_texte': a.date.strftime('%d/%m/%Y'),
            'aujourdhui': a.date == timezone.localdate(),
            'effectue_par': _inf_nom(dernier.infirmiere) if dernier else '',
            'motif': dernier.motif or '' if dernier else '',
            'heure': dernier.date_heure.strftime('%H:%M') if dernier and dernier.date_heure else '',
            # Un constat AUTOMATIQUE n'a pas d'auteur : l'écran doit le dire,
            # plutôt que d'afficher « par  » avec un nom vide. C'est aussi ce qui
            # explique à l'infirmière pourquoi ce soin apparaît là sans que
            # personne ne l'ait déclaré.
            'automatique': bool(dernier and dernier.hors_delai and dernier.infirmiere_id is None),
            'hors_delai': bool(dernier.hors_delai) if dernier else False,
        })

    return render(request, 'suivi_traitements.html', {
        'date': d.isoformat(),
        # Date du jour, servie à l'écran : un RATTRAPAGE se pose toujours
        # aujourd'hui, et le gabarit a besoin de cette date sans pouvoir la
        # déduire de celle qui est affichée (qui peut être un jour passé).
        'aujourdhui': timezone.localdate().isoformat(),
        'groupes': groupes,
        # La tournée, découpée par journée d'activité (« Aujourd'hui », « Hier »,
        # puis les dates). Le gabarit itère les sections ; chaque section rend
        # les mêmes cartes que l'historique, via le même bloc partagé.
        'sections_jour': sections_jour,
        'relances': relances,
        'total_lignes': sum(len(g['lignes']) for g in groupes),
        'total_lignes_jour': total_lignes_jour,
    })


def _prescriptions_historique_medecin(user, doc):
    """TOUTES les prescriptions des patients de ce médecin — les onglets d'historique.

    POURQUOI CE PÉRIMÈTRE DIFFÈRE DES AUTRES ONGLETS. Ceux-ci partent des
    CONSULTATIONS du médecin : ils montrent ce qu'IL suit. Un historique de
    patient doit remonter plus loin — les prescriptions d'un confrère qui l'a
    repris, celles d'un épisode antérieur. Sans cela, « l'évolution complète des
    traitements du patient » ne serait qu'un second exemplaire de la vue active,
    sous un autre titre. On part donc des PATIENTS (`patients_du_medecin`), puis
    de toutes leurs prescriptions.

    Le filtre de TYPE reste celui de tout le suivi : un traitement `EXTERNE` n'a
    ni moment ni administration, il n'a rien à faire dans un historique de suivi
    — il vit dans l'ordonnance et dans « Mes prescriptions ».

    CLOISONNEMENT — il compte particulièrement ici, puisque la requête ne part
    plus d'une consultation dont la société aurait déjà été contrôlée. La règle
    est celle de la relève de l'écran infirmier, à l'identique : la société
    entière (`succursales_accessibles` couvre tous les sites de l'établissement)
    et les dossiers SANS société, tolérés parce qu'antérieurs au rattachement.
    Un compte sans succursale n'obtient RIEN plutôt qu'un élargissement — même
    choix que `_refus_si_hors_societe`. Le superutilisateur n'est pas filtré :
    c'est le recours administratif, comme partout ailleurs.

    Une prescription SANS consultation n'a pas de patient : elle n'apparaît donc
    pas ici — comme dans les autres onglets.
    """
    from .models import PrescriptionMedicale
    from parametrage.models import succursales_accessibles

    qs = PrescriptionMedicale.objects.filter(
        type_traitement__code__in=CODES_TYPES_SUIVI_INFIRMIER)

    if not user.is_superuser:
        if doc is None:
            return qs.none()
        qs = qs.filter(
            consultation__patient_id__in=Subquery(patients_du_medecin(doc.id)))
        societes = list(succursales_accessibles(user).values_list('pk', flat=True))
        if not societes:
            return qs.none()
        qs = qs.filter(Q(sirccussal__in=societes) | Q(sirccussal__isnull=True))

    # Les MÊMES chargements que l'écran : sans eux, chaque ligne coûterait des
    # requêtes en plus, et `str(pr.type_traitement)` en lirait deux de plus par
    # prescription (`TypeTraitement.__str__` lit sa société).
    return qs.select_related(
        'consultation', 'consultation__patient',
        'consultation__patient__service_soin', 'consultation__medecin',
        'infirmiere', 'type_traitement__sirccussal').prefetch_related(
            Prefetch('lignes',
                     queryset=PrescriptionLigne.objects.select_related('emballage')))


# ----------------------------------------------------------------------
# Vue médecin : détail par traitement (P8) + vue globale du jour (P9)
# ----------------------------------------------------------------------
@login_required
def suivi_medecin_page(request):
    """Écran médecin de supervision (LECTURE SEULE — tâche 53, §5 à §9).

    Regroupe, pour TOUTES les consultations affectées au médecin connecté :
    - les lignes de prescription et leur suivi quotidien (Matin/Midi/Soir),
      RANGÉES PAR PATIENT ;
    - l'état global du jour par moment ;
    - les soins/traitements infirmiers et leurs observations.

    §5 — STRICTEMENT LECTURE SEULE. `ecrire=False` plus bas : consulter un
    dossier n'est pas un acte médical, l'écran ne matérialise aucune occurrence
    et ne solde aucun retard. L'état affiché est pourtant le même que celui de
    l'infirmière — un soin dont l'échéance est passée y est bien « hors délai »,
    calculé sans être persisté. Aucun bouton d'action ne figure non plus dans le
    gabarit : le médecin ne peut ni administrer, ni cocher un moment, ni saisir
    un motif, ni changer l'état d'un traitement.

    §7 — MÊMES INFORMATIONS QUE L'INFIRMIÈRE : patient, prescription, produit,
    forme, unité, quantité, posologie, type, injectable ou comprimé, moments,
    moment effectué / non effectué / hors délai, motif, état final et historique.
    Elles viennent de la MÊME construction (`_groupes_suivi`), donc elles ne
    peuvent pas diverger de l'écran infirmier.

    TÂCHE 55 — QUATRE ONGLETS, DEUX RÉGIMES :

      1. « Par patient »        — les traitements ACTIFS, une carte par patient ;
      2. « Vue globale du jour » — les moments ATTENDUS aujourd'hui, lignes
                                   actives seulement ;
      3. « Historique par patient » — TOUT le dossier de traitement du patient
                                   (toutes ses prescriptions, quel que soit le
                                   prescripteur), une carte par patient ;
      4. « Vue globale historique » — le même ensemble, à plat, du plus récent
                                   au plus ancien.

    Les onglets 3 et 4 ne sont PAS une seconde vue active : ils remontent tout,
    terminés compris, parce que c'est là que vivent les statuts déjà enregistrés
    — effectué, non effectué, hors délai, repris avec motif. Ce qui quitte les
    vues actives est ici.
    """
    # `TraitementInfirmier` et `ObservationInfirmiere` ne sont plus importés :
    # l'onglet « Soins infirmiers » qu'ils alimentaient est devenu la liste des
    # rapports de prise en charge, qui vient de `RapportSurveillanceInfirmiere`
    # (importé au niveau du module).
    from .models import PrescriptionMedicale, PrescriptionLigne as PL, Medecin

    raw_date = (request.GET.get('date') or '').strip()
    try:
        d = date_cls.fromisoformat(raw_date) if raw_date else timezone.localdate()
    except Exception:
        d = timezone.localdate()

    doc = Medecin.objects.filter(user_id=request.user.id).first()

    # --- Prescriptions des consultations affectées à ce médecin ---
    qs = PrescriptionMedicale.objects.select_related(
        'consultation', 'consultation__patient',
        'consultation__patient__service_soin', 'consultation__medecin',
        'infirmiere').prefetch_related(
            # `emballage` (forme / unité) est lu pour CHAQUE ligne : sans ce
            # `select_related` dans le prefetch, chaque ligne coûterait une
            # requête supplémentaire.
            Prefetch('lignes',
                     queryset=PrescriptionLigne.objects.select_related('emballage')))
    if not request.user.is_superuser:
        # Même règle que l'espace Consultation : le périmètre se lit au MÉDECIN
        # DE RÉFÉRENCE de l'épisode (dernier passage portant un médecin), et non
        # au seul champ `Consultation.medecin`. Un patient repris par un
        # confrère ne doit plus apparaître ici, un retour de soins affecté à une
        # infirmière ne doit pas l'en faire disparaître.
        if doc is None:
            # Un compte sans fiche médecin (superuser mis à part) n'a aucun
            # patient : on renvoie un écran vide plutôt qu'une erreur 500 sur
            # `doc.id`.
            qs = qs.none()
        else:
            qs = qs.filter(consultation_id__in=Subquery(consultations_du_medecin(doc.id)))
    # §6 — MÊME PÉRIMÈTRE QUE LE SUIVI INFIRMIER : seuls les types qui relèvent
    # réellement d'une prise en charge infirmière. Un traitement `EXTERNE` n'a ni
    # moment ni administration ; l'afficher ici réclamerait des soins qui
    # n'existent pas, et le médecin croirait à une tournée oubliée.
    qs = qs.filter(type_traitement__code__in=CODES_TYPES_SUIVI_INFIRMIER)

    # La MÊME construction que l'écran infirmier, en LECTURE SEULE : les statuts,
    # les moments, les états finaux et les progressions ne sont pas recalculés
    # ici. Deux logiques divergeraient, et le médecin lirait autre chose que
    # l'infirmière sur le même soin.
    # TÂCHE 55 — ONGLET 1 « PAR PATIENT » : LES ACTIFS SEULEMENT.
    # Cet onglet montrait tout, terminés compris. Deux raisons de le filtrer :
    #   * la règle finale de la tâche 55 — « vues actives = actifs seulement » —
    #     doit être la même des deux côtés, chez l'infirmière comme chez le
    #     médecin ;
    #   * sans ce filtre, cet onglet et le nouvel « Historique par patient »
    #     auraient affiché la même chose, sous deux titres différents.
    groupes = _groupes_suivi(qs, d, ecrire=False, actifs_seulement=True)
    # §8 et §9 — REGROUPÉ PAR PATIENT : une carte par patient, qui contient ses
    # prescriptions, au lieu d'une carte par prescription.
    patients = _groupes_par_patient(groupes)

    # ONGLET 2 « VUE GLOBALE DU JOUR » : même périmètre actif. Une prescription
    # arrivée à son terme n'a plus rien à y faire — et comme `etat_final` ne
    # s'applique QU'aux lignes terminées, ce filtre les en fait disparaître
    # entièrement, ce que la tâche 55 demande explicitement.
    lignes_qs = PL.objects.filter(prescription__in=qs)
    moments = vue_jour_moments(d, lignes_qs, ecrire=False, actifs_seulement=True)

    # ONGLETS 3 et 4 — HISTORIQUE : UNE SEULE CONSTRUCTION POUR LES DEUX.
    #
    # L'onglet 3 le range par patient, l'onglet 4 le rend à plat, du plus récent
    # au plus ancien : c'est le même jeu de données, présenté de deux façons. Le
    # construire deux fois garantirait qu'ils finissent par diverger.
    qs_histo = _prescriptions_historique_medecin(request.user, doc)
    groupes_histo = _groupes_suivi(qs_histo, d, ecrire=False)
    patients_histo = _groupes_par_patient(groupes_histo)

    # --- Rapports de PRISE EN CHARGE (ex-onglet « Soins infirmiers ») ---
    #
    # L'onglet listait les `TraitementInfirmier` AFFECTÉS avec leur dernier
    # soin : il disait QUI devait faire quoi, jamais CE QUI AVAIT ÉTÉ OBSERVÉ.
    # Le médecin a besoin du contraire — les observations réellement consignées
    # par l'infirmière sur SES prescriptions (D / A / R), celles qui portent la
    # surveillance du patient pendant la prise en charge.
    #
    # Elles vivent déjà dans `RapportSurveillanceInfirmiere`, avec sa page, son
    # détail et son impression : on les RÉUTILISE, on n'en crée pas une seconde.
    #
    # PÉRIMÈTRE — le même que celui des prescriptions ci-dessus, pour que les
    # trois onglets désignent les mêmes patients. Le rapport porte le lien
    # direct (`consultation`) et, pour les plus anciens, seulement la
    # prescription : on accepte les deux, sans quoi une fiche historique
    # disparaîtrait de l'écran du médecin qui l'a demandée.
    # La liste est rendue telle quelle, SANS recopie en dictionnaires : le
    # gabarit partagé (`includes/rapports_infirmiers_table.html`) lit les mêmes
    # champs que la page « Rapports infirmiers », sur les mêmes objets. Recopier
    # les valeurs dans un dictionnaire à clés choisies, c'est ce qui avait
    # produit un tableau à la présentation différente de l'original.
    # Portée par le rôle, définie UNE fois — la page « Rapports infirmiers »
    # appelle la même fonction, donc les deux écrans ne peuvent pas montrer des
    # choses différentes au même utilisateur.
    rapports = rapports_visibles(request.user)

    return render(request, 'suivi_medecin.html', {
        'date': d.isoformat(),
        # `groupes` reste transmis pour la compatibilité des appelants, mais
        # AUCUN gabarit ne le lit : l'onglet « vue globale du jour » raisonne par
        # moment (`moments`), pas par prescription. Depuis la tâche 55 il ne
        # contient plus que les lignes actives — ne pas s'en servir pour un
        # historique, `groupes_histo` est là pour ça.
        'groupes': groupes,
        # §8/§9 : la vue principale, une carte PAR PATIENT — ACTIFS seulement.
        'patients': patients,
        # Tâche 55 : les deux onglets d'historique, construits une seule fois.
        'patients_histo': patients_histo,
        'groupes_histo': groupes_histo,
        'moments': moments,
        'rapports': rapports,
        'nb_consult_presc': qs.count(),
        'nb_rapports': rapports.count(),
        # DEUX compteurs de patients, et non un seul ambigu : l'onglet actif et
        # l'historique ne comptent pas les mêmes personnes.
        'nb_patients': len(patients),
        'nb_patients_histo': len(patients_histo),
        'nb_lignes_histo': sum(len(g['lignes']) for g in groupes_histo),
    })
