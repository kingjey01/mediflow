# -*- coding: utf-8 -*-
"""FEUILLE DE SURVEILLANCE DES SIGNES VITAUX (tâche 66).

L'écran de l'INFIRMIÈRE pour suivre les constantes d'un patient dans le temps.

CE QUI EXISTAIT DÉJÀ, ET QUI EST RÉUTILISÉ. Les signes vitaux vivaient sur
`Consultation` (ceux du premier passage) et sur `Passage` (ceux de chaque venue).
Cette organisation reste la source des écrans qui les lisent — le dossier
patient, la consultation, les suivis de traitement. Elle obligeait en revanche à
ouvrir une consultation ET à désigner un médecin pour relever une tension, ce qui
n'a pas de sens quand c'est l'infirmière qui suit le patient.

CE QUI EST AJOUTÉ. `MesureSignesVitaux` (voir `models.py`) porte la même
nomenclature avec des relations TOUTES facultatives. Chaque passage y dépose
automatiquement son relevé (voir `signaux.py`), et l'infirmière peut y ajouter
des mesures autonomes, sans consultation ni médecin.

CET ÉCRAN NE CRÉE PAS DE DEUXIÈME LOGIQUE MÉTIER : il lit et écrit le modèle,
avec les mêmes noms de champs que `Passage`, et s'appuie sur les garde-fous
existants du projet (`require_patient_service`, `_refus_si_poste_interdit`,
`for_user_sirccussal`, `session_active`).

PÉRIMÈTRE : LA SUCCURSALE. Patients, consultations et mesures sont lus via
`for_user_sirccussal` — le filtre qu'emploie déjà la liste des patients de la
prise en charge. Une prise en charge de la succursale A ne voit que les patients
de A ; ceux de B lui sont introuvables. Les RÉFÉRENTIELS (services de soins),
eux, restent partagés par toute la société (`filtrer_par_societe`), comme sur
tous les autres écrans du projet.

DEUX NIVEAUX DE DROIT, DÉCIDÉS PAR LE POSTE ACTIF :

  * AFFECTATION et INFIRMIER — consulter, imprimer, ENREGISTRER une mesure ;
  * MEDECIN — consulter et imprimer seulement. Le médecin suit l'état de ses
    patients sans relever les constantes, ce qui reste le fait de l'infirmière.
"""
import json

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_time

from django.db.models import Count, F, Subquery

from parametrage.models import filtrer_par_societe
from stock.contexts import session_active

from .models import (Consultation, CustomUser, Medecin, MesureSignesVitaux,
                     Patient, PrescriptionMedicale, ServiceSoin,
                     est_medecin_superviseur, patients_du_medecin)
from .rapport_theme import (THEME_GRAY, THEME_LIGHT, THEME_PRIMARY,
                            dessiner_entete_et_pied, identite_document,
                            marge_haute, tableau_identite)
from .views import (_age_texte, _categorie_texte, _infirmieres_utilisables,
                    _refus_si_poste_interdit, require_patient_service)

# POSTES AUTORISÉS À CONSULTER la feuille. Le MÉDECIN y accède en LECTURE SEULE
# — voir et imprimer — pour suivre l'état de ses patients ; il n'y enregistre
# aucune mesure, ce relevé étant celui de l'infirmière.
POSTES_LECTURE = ('AFFECTATION', 'INFIRMIER', 'MEDECIN')

# POSTES AUTORISÉS À ÉCRIRE une mesure.
POSTES_SAISIE = ('AFFECTATION', 'INFIRMIER')

# Les mesures de la feuille, dans l'ordre où elles s'impriment. Une seule
# définition : le tableau HTML, le formulaire d'ajout et le rapport s'y réfèrent,
# et une colonne ajoutée demain apparaît aux trois endroits.
COLONNES = (
    ('date', 'Date'),
    ('heure', 'Heure'),
    ('temperature', 'To C'),
    ('tention', 'T.A mm/Hg'),
    ('pouls', 'Pouls b/m'),
    ('frequence_respiratoire', 'FR c/m'),
    ('saturation', 'SPO2 %'),
    ('obs', 'OBS'),
    ('infirmiere', 'Nom infirmier'),
    ('signature', 'Signature'),
)


# ---------------------------------------------------------------------------
# Périmètre
# ---------------------------------------------------------------------------

def _patients_autorises(user, poste=None):
    """Les patients que cet utilisateur a le droit de consulter. DEUX RÈGLES.

    LA SUCCURSALE, D'ABORD — `for_user_sirccussal`, le filtre qu'emploie déjà la
    liste des patients de la prise en charge (`listePatient`). Une prise en
    charge de la succursale A ne voit donc QUE les patients de A.
    `filtrer_par_societe` aurait été PLUS LARGE : il ouvre tous les sites d'une
    même personne morale. Il reste réservé aux RÉFÉRENTIELS (services de soins),
    partagés à dessein par toute la société.

    LE MÉDECIN ENSUITE, ET PLUS ÉTROIT ENCORE : il ne suit que SES patients, via
    `patients_du_medecin` — la règle DÉJÀ définie dans `models.py`, où c'est le
    DERNIER PASSAGE portant un médecin qui dit à qui le patient appartient. Un
    patient réorienté vers un confrère sort donc de sa feuille, sans qu'aucune
    mesure ni aucun passage ne soit effacé.

    EXCEPTION — LE MÉDECIN SUPERVISEUR retrouve TOUTE sa succursale : tous les
    patients, suivis par tous les médecins, avec leurs mesures rattachées à une
    consultation comme leurs mesures indépendantes. C'est le périmètre des postes
    AFFECTATION et INFIRMIER, pour un praticien qui doit pouvoir contrôler et
    imprimer l'ensemble des feuilles de surveillance de son site.

    LA RÈGLE DE SUPERVISION N'EST PAS RÉÉCRITE ICI : c'est
    `est_medecin_superviseur` (`models.py`), la source de vérité de la tâche 65,
    que lisent déjà le menu et les écrans de supervision. La condition de POSTE
    qui l'accompagne (`session_active == 'MEDECIN'`) est déjà remplie — on est
    dans la branche `poste == 'MEDECIN'` — si bien que la composition reproduit
    exactement `peut_consulter_supervision`. Le superviseur ne GAGNE aucun droit
    d'écriture : il reste au poste MÉDECIN, donc en lecture seule (voir
    `mesure_signes_vitaux_enregistrer`).

    ÉLARGISSEMENT CIRCONSCRIT À CET ONGLET : ce module n'est utilisé que par la
    feuille de surveillance. Les autres écrans du médecin gardent leur périmètre,
    y compris ceux de la supervision de la tâche 65, qui a le sien.
    """
    patients = Patient.objects.for_user_sirccussal(user)
    if poste != 'MEDECIN':
        return patients
    if est_medecin_superviseur(user):
        return patients
    medecin = Medecin.objects.filter(user_id=user.id).first()
    return patients.filter(
        id__in=Subquery(patients_du_medecin(medecin.id if medecin else None)))


def _patients_suivis(user, poste=None):
    """Les patients à PROPOSER sur la feuille : ceux d'une consultation OUVERTE.

    JAMAIS tous les patients de la base (§4) : une feuille de surveillance part
    des patients réellement pris en charge. Le filtre est fait ici, en base, et
    non dans le gabarit. Le périmètre des patients autorisés est appliqué par
    `_patients_autorises`, pour que la liste et la fiche ne puissent pas
    diverger.
    """
    consultations = (Consultation.objects
                     .filter(statut='EN_COURS', patient__isnull=False,
                             patient_id__in=Subquery(
                                 _patients_autorises(user, poste).values('id')))
                     .select_related('patient', 'medecin', 'service_soin')
                     .order_by('-created_at'))
    vus, patients = set(), []
    for consult in consultations:
        if consult.patient_id in vus:
            continue
        vus.add(consult.patient_id)
        patients.append(consult.patient)
    return patients


def _mesures_du_patient(patient):
    """Toutes les mesures d'un patient, dans l'ordre chronologique.

    Aucune n'est écartée ni écrasée : c'est le §8 — l'historique s'empile, il ne
    se remplace pas.

    ON NE FILTRE PAS ICI SUR `sirccussal`. Le périmètre est déjà appliqué en
    amont, sur le PATIENT (voir `_patients_suivis` et la relecture du patient
    dans `feuille_surveillance`) : un dossier auquel on a accès l'est en entier.
    Filtrer une seconde fois sur la mesure écarterait au contraire les relevés
    anciens dont la succursale n'a pas été estampillée — exactement ceux qu'une
    feuille de surveillance doit retrouver.
    """
    return (MesureSignesVitaux.objects
            .filter(patient=patient)
            .select_related('consultation', 'passage', 'medecin', 'infirmiere',
                            'consultation__medecin')
            .order_by('date', 'heure', 'id'))


def _groupes_chronologiques(patient):
    """Les mesures regroupées par consultation, les autonomes à part.

    Rend une liste de groupes, chacun portant son libellé et ses mesures : le
    gabarit et le rapport n'ont plus qu'à boucler, sans reconstruire la logique.
    L'ordre des groupes suit la chronologie — la première mesure d'un épisode
    place l'épisode.
    """
    groupes, index = [], {}
    for mesure in _mesures_du_patient(patient):
        cle = mesure.consultation_id
        if cle not in index:
            index[cle] = {'consultation': mesure.consultation, 'mesures': []}
            groupes.append(index[cle])
        index[cle]['mesures'].append(mesure)

    for groupe in groupes:
        consult = groupe['consultation']
        if consult is None:
            groupe['libelle'] = "Mesures indépendantes"
        else:
            quand = (timezone.localtime(consult.created_at).strftime('%d/%m/%Y')
                     if consult.created_at else 'date inconnue')
            medecin = consult.medecin.Nom if consult.medecin else None
            groupe['libelle'] = ("Consultation du %s%s"
                                 % (quand, " — Dr. %s" % medecin if medecin else ""))
    return groupes


def _emplacement_lit(patient):
    """Le lit du patient, s'il est conservé à l'établissement.

    Le lit n'est pas porté par le patient : il vient de l'EMPLACEMENT de sa
    prescription (relation existante, `PrescriptionMedicale.emplacement`). On ne
    devine rien — sans prescription ni emplacement, la feuille s'imprime sans
    numéro de lit.
    """
    presc = (PrescriptionMedicale.objects
             .filter(consultation__patient=patient, emplacement__isnull=False)
             .select_related('emplacement')
             .order_by('-created_at').first())
    return presc.emplacement.lit if presc and presc.emplacement else None


# ---------------------------------------------------------------------------
# Écran
# ---------------------------------------------------------------------------

def _nom_infirmiere(mesure):
    """Nom affichable de l'auteur d'une mesure. Jamais l'objet."""
    if not mesure.infirmiere_id:
        return ''
    return (mesure.infirmiere.get_full_name() or mesure.infirmiere.username or '')


def _mesure_json(mesure):
    """Une mesure en dictionnaire, pour le modal de détail.

    MÊMES LIBELLÉS QUE LA FEUILLE : un écran et son propre modal qui nomment
    différemment la même constante obligent à se demander s'il s'agit de la même.
    """
    return {
        'id': mesure.id,
        'date': mesure.date.strftime('%d/%m/%Y') if mesure.date else '',
        'heure': mesure.heure.strftime('%H:%M') if mesure.heure else '',
        'temperature': mesure.temperature or '',
        'tention': mesure.tention or '',
        'pouls': mesure.pouls or '',
        'frequence_respiratoire': mesure.frequence_respiratoire or '',
        'saturation': mesure.saturation or '',
        'obs': mesure.obs or '',
        'infirmiere': _nom_infirmiere(mesure),
    }


@login_required
@require_patient_service(services=POSTES_LECTURE)
def feuille_surveillance(request):
    """L'écran : formulaire de mesure, puis les CONSULTATIONS du patient.

    DISPOSITION EN UN SEUL PANNEAU (tâche 67, §1). L'ancienne version séparait la
    liste des patients à gauche et la feuille à droite ; les deux panneaux sont
    remplacés par une colonne unique : le formulaire en haut, le tableau des
    consultations en dessous, et le détail dans un MODAL — jamais dans un second
    panneau.

    OUVERT AUSSI AU MÉDECIN, en LECTURE. Le gabarit masque le formulaire
    d'ajout, mais ce n'est pas lui qui protège : c'est la vue d'enregistrement
    qui refuse l'écriture, sur le POSTE ACTIF.
    """
    # Le poste actif est lu UNE fois : il décide à la fois du périmètre (le
    # médecin ne voit que ses patients) et du droit d'écrire.
    poste = session_active(request)
    patients = _patients_suivis(request.user, poste)

    patient_id = request.GET.get('patient')
    patient = None
    if patient_id:
        # Le patient est relu DANS LE PÉRIMÈTRE de l'utilisateur : un identifiant
        # forgé dans l'URL ne doit pas ouvrir le dossier d'une autre succursale
        # (§13). On cherche parmi les patients suivis, puis dans le périmètre
        # AUTORISÉ — `for_user_sirccussal` exclut ce qui ne lui appartient pas, si
        # bien que le dossier d'une autre succursale est INTROUVABLE, et non
        # « trouvé puis refusé » : le refus ne confirme pas son existence.
        patient = next((p for p in patients if str(p.id) == str(patient_id)), None)
        if patient is None:
            patient = (_patients_autorises(request.user, poste)
                       .filter(id=patient_id).first())

    # TOUTES les consultations du patient — ouvertes COMME clôturées (§3). Une
    # consultation terminée reste consultable : c'est là que se lit l'historique.
    # TOUTES initialisées AVANT le `if` : sans patient sélectionné, le bloc
    # ci-dessous n'est pas exécuté, et une seule variable oubliée ici ferait
    # échouer la page entière à l'ouverture.
    consultations, consultations_ouvertes, independantes, mesures_patient = [], [], [], []
    if patient is not None:
        consultations = list(
            Consultation.objects.for_user_sirccussal(request.user)
            .filter(patient=patient)
            .select_related('medecin', 'infirmiere', 'service_soin')
            # Les passages sont COMPTÉS en base : le tableau affiche une colonne
            # « Passages », et les compter en Python ferait une requête par ligne.
            .annotate(nb_passages=Count('passages', distinct=True))
            .order_by('-created_at'))
        # Les épisodes EN COURS d'abord : ce sont ceux sur lesquels on travaille.
        # À statut égal, le plus récent en tête.
        consultations.sort(key=lambda c: (c.statut != 'EN_COURS',
                                          -(c.created_at.timestamp() if c.created_at else 0)))
        # Seules les consultations OUVERTES sont rattachables à une nouvelle
        # mesure : on n'écrit pas dans un épisode clôturé.
        consultations_ouvertes = [c for c in consultations if c.statut == 'EN_COURS']

        # LES MESURES INDÉPENDANTES N'APPARTIENNENT À AUCUNE CONSULTATION : le
        # tableau des consultations ne peut donc pas les montrer. Elles sont
        # rendues à part (tâche 68) — sans quoi une mesure saisie hors épisode
        # disparaîtrait de l'écran, alors qu'elle doit rester dans l'historique
        # de surveillance du patient.
        independantes = [_mesure_json(m) for m in
                         _mesures_du_patient(patient).filter(passage__isnull=True,
                                                             consultation__isnull=True)]

        # TOUTES les mesures du patient, pour la rubrique « Mesures
        # enregistrées » : la plus récente EN TÊTE, parce qu'on vient lire ce
        # qui vient d'être relevé. `nulls_last` sur l'heure — en tri descendant
        # PostgreSQL place les NULL en PREMIER, et une heure inconnue passerait
        # pour la plus récente.
        mesures_patient = []
        for mesure in (_mesures_du_patient(patient)
                       .order_by(F('date').desc(),
                                 F('heure').desc(nulls_last=True),
                                 F('id').desc())):
            ligne = _mesure_json(mesure)
            # ORIGINE : rattachée à une consultation, ou autonome. C'est la
            # distinction que la rubrique doit rendre lisible — les deux vivent
            # dans la même table et se ressemblent.
            ligne['consultation'] = ('#%s' % mesure.consultation_id
                                     if mesure.consultation_id else '—')
            ligne['passage'] = (mesure.passage.date_arrivee.strftime('%d/%m/%Y')
                                if mesure.passage_id and mesure.passage.date_arrivee
                                else '—')
            ligne['origine'] = mesure.get_origine_display()
            mesures_patient.append(ligne)

    # Le formulaire n'est proposé QUE si le poste actif y a droit. Le MÉDECIN
    # consulte et imprime, il ne relève pas.
    return render(request, 'feuille_surveillance.html', {
        'patients': patients,
        'patient': patient,
        'consultations': consultations,
        'consultations_ouvertes': consultations_ouvertes,
        'independantes': independantes,
        'mesures_patient': mesures_patient,
        'colonnes': COLONNES,
        'peut_saisir': poste != 'MEDECIN',
        # Infirmier(ère)s réellement affectables : même filtre backend que les
        # autres écrans (`_infirmieres_utilisables`), pour que la liste ne
        # diverge pas d'un formulaire à l'autre.
        # L'UTILISATEUR EST PASSÉ (demande utilisateur) : c'est ce qui borne la
        # liste à SA succursale et y fait figurer SON nom, même sans
        # l'affectation INFIRMIER. Sans cet argument, le champ retombait sur le
        # premier nom de la liste — celui de quelqu'un d'autre —, et la
        # présélection du gabarit ne pouvait pas s'appliquer.
        'infirmieres': _infirmieres_utilisables(request.user),
        'service_soins': (filtrer_par_societe(ServiceSoin.objects, request.user)
                          .filter(actif=True).order_by('ordre', 'designation')),
        'aujourd_hui': timezone.localdate(),
    })


@login_required
@require_patient_service(services=POSTES_LECTURE)
def mesures_consultation_detail(request):
    """GET ?consultation_id= -> la consultation, ses passages et leurs mesures.

    POURQUOI UN ENDPOINT PROPRE À CET ÉCRAN. La feuille lit `MesureSignesVitaux`,
    alors que le modal d'« Évolution consultation » lit `Passage`. Réutiliser ce
    dernier ferait DISPARAÎTRE de ce modal les mesures indépendantes rattachées à
    la consultation, et l'écran contredirait son propre détail. On sert donc la
    même source que la feuille — le mécanisme (modal + `$.getJSON`) reste, lui,
    identique.

    Les passages sont rendus DANS L'ORDRE CHRONOLOGIQUE, chacun avec ses mesures :
    c'est le §5 — consultation, puis passage, puis signes vitaux.
    """
    consultation = (Consultation.objects.for_user_sirccussal(request.user)
                    .filter(id=request.GET.get('consultation_id') or 0)
                    .select_related('patient', 'medecin', 'infirmiere', 'service_soin')
                    .first())
    if consultation is None:
        return JsonResponse({'error': 'Consultation introuvable.'}, status=404)

    # Le PATIENT est vérifié, pas seulement la consultation : c'est lui qui porte
    # le périmètre (succursale, et ses patients pour un médecin).
    if consultation.patient_id is None or not _patients_autorises(
            request.user, session_active(request)).filter(
                id=consultation.patient_id).exists():
        return JsonResponse({'error': 'Consultation introuvable.'}, status=404)

    mesures = (MesureSignesVitaux.objects
               .filter(consultation=consultation)
               .select_related('infirmiere', 'passage')
               .order_by('date', 'heure', 'id'))

    par_passage, independantes = {}, []
    for mesure in mesures:
        if mesure.passage_id:
            par_passage.setdefault(mesure.passage_id, []).append(mesure)
        else:
            independantes.append(mesure)

    passages = []
    for rang, passage in enumerate(consultation.passages.all(), 1):
        passages.append({
            'numero': rang,
            'date': passage.date_arrivee.strftime('%d/%m/%Y') if passage.date_arrivee else '',
            'heure': passage.heure_arrivee.strftime('%H:%M') if passage.heure_arrivee else '',
            'motif': passage.motif.designation if passage.motif else '',
            'mesures': [_mesure_json(m) for m in par_passage.get(passage.id, [])],
        })

    return JsonResponse({
        'consultation': {
            'id': consultation.id,
            'patient': consultation.patient.nom if consultation.patient else '',
            'fiche': _numero_fiche(consultation.patient) if consultation.patient else '—',
            'debut': (consultation.created_at.strftime('%d/%m/%Y %H:%M')
                      if consultation.created_at else ''),
            'statut': consultation.get_statut_display() or '',
            'statut_code': consultation.statut or '',
            'medecin': consultation.medecin.Nom if consultation.medecin else '',
            'infirmiere': (consultation.infirmiere.get_full_name()
                           or consultation.infirmiere.username
                           if consultation.infirmiere else ''),
            'service': (consultation.service_soin.designation
                        if consultation.service_soin else ''),
        },
        'passages': passages,
        'independantes': [_mesure_json(m) for m in independantes],
    }, safe=False)


# ---------------------------------------------------------------------------
# Ajout d'une mesure
# ---------------------------------------------------------------------------

@login_required
@require_patient_service(services=POSTES_SAISIE)
def mesure_signes_vitaux_enregistrer(request):
    """Crée UNE mesure. Chaque appel ajoute une ligne — il n'en remplace aucune.

    `passage` reste NULL : une mesure saisie ici est autonome par construction.
    `consultation` et `infirmiere` sont FACULTATIFS (§6, §7) — c'est ce qui
    permet à l'infirmière de relever sans ouvrir d'épisode ni désigner de
    médecin.

    LE MÉDECIN EST REFUSÉ ICI, sur le POSTE ACTIF. Le compte d'un médecin peut
    porter plusieurs affectations ; c'est le poste réellement ouvert qui dit ce
    qu'il fait. Le bouton masqué dans le gabarit ne suffit jamais : la règle est
    prononcée ici, pour tout appel — y compris une requête forgée.
    """
    if request.method != 'POST':
        return JsonResponse({'error': "Méthode non autorisée."}, status=405)

    refus = _refus_si_poste_interdit(
        request, ('MEDECIN',),
        "Le poste MÉDECIN consulte et imprime la feuille de surveillance, mais "
        "n'y enregistre pas de mesure : le relevé des constantes relève de la "
        "prise en charge ou de l'infirmière.")
    if refus:
        return JsonResponse({'error': refus}, status=403)

    try:
        data = json.loads(request.body)
    except ValueError:
        return JsonResponse({'error': "Requête illisible."}, status=400)

    # LE PATIENT EST RELU DANS LA SOCIÉTÉ DE L'UTILISATEUR : le champ vient du
    # navigateur, et rien n'autorise à écrire une mesure sur le dossier d'une
    # autre société en changeant un identifiant (§13).
    patient = (Patient.objects.for_user_sirccussal(request.user)
               .filter(id=data.get('patient') or 0).first())
    if patient is None:
        return JsonResponse({'error': "Patient introuvable ou non autorisé."}, status=400)

    # La date est OBLIGATOIRE : une mesure sans date ne se place dans aucune
    # chronologie, et la feuille perdrait sa raison d'être.
    date_mesure = parse_date((data.get('date') or '').strip())
    if date_mesure is None:
        return JsonResponse({'error': "La date de la mesure est obligatoire."}, status=400)

    consultation = None
    consultation_id = data.get('consultation')
    if consultation_id:
        consultation = (Consultation.objects.for_user_sirccussal(request.user)
                        .filter(id=consultation_id, patient=patient).first())
        if consultation is None:
            return JsonResponse({
                'error': "Consultation introuvable ou non autorisée."
            }, status=400)

    infirmiere = None
    infirmiere_id = data.get('infirmiere')
    if infirmiere_id:
        infirmiere = CustomUser.objects.filter(id=infirmiere_id).first()
        if infirmiere is None:
            return JsonResponse({'error': "Infirmier(ère) introuvable."}, status=400)
    else:
        # À défaut de choix explicite, la mesure est attribuée à l'auteur du
        # relevé : une mesure médicale sans auteur ne se défend pas.
        infirmiere = request.user

    mesure = MesureSignesVitaux.objects.create(
        patient=patient,
        consultation=consultation,
        passage=None,
        # Le médecin n'est JAMAIS repris de la consultation : cette mesure est
        # celle de l'infirmière, et la rattacher à un médecin lui rendrait un
        # sens qu'elle n'a pas.
        medecin=None,
        infirmiere=infirmiere,
        origine='INDEPENDANTE',
        date=date_mesure,
        heure=parse_time((data.get('heure') or '').strip()),
        temperature=(data.get('temperature') or '').strip(),
        tention=(data.get('tention') or '').strip(),
        pouls=(data.get('pouls') or '').strip(),
        frequence_respiratoire=(data.get('frequence_respiratoire') or '').strip(),
        saturation=(data.get('saturation') or '').strip(),
        obs=(data.get('obs') or '').strip(),
    )
    return JsonResponse({
        'message': "Mesure enregistrée.",
        'id': mesure.id,
        'nb_mesures': _mesures_du_patient(patient).count(),
    }, safe=False)


# ---------------------------------------------------------------------------
# Impression
# ---------------------------------------------------------------------------

def _valeur(mesure, champ):
    """Valeur imprimable d'une colonne, ou une chaîne vide.

    `infirmiere` est une relation : on imprime le NOM, jamais l'objet. Les
    autres colonnes sont des chaînes, déjà vides quand rien n'a été relevé.
    """
    if champ == 'infirmiere':
        if not mesure.infirmiere_id:
            return ''
        return (mesure.infirmiere.get_full_name()
                or mesure.infirmiere.username or '')
    if champ == 'signature':
        # La case est LAISSÉE VIDE : elle se signe à la main sur le papier.
        return ''
    if champ == 'date':
        return mesure.date.strftime('%d/%m/%Y') if mesure.date else ''
    if champ == 'heure':
        return mesure.heure.strftime('%H:%M') if mesure.heure else ''
    valeur = getattr(mesure, champ, '') or ''
    return str(valeur)


@login_required
@require_patient_service(services=POSTES_LECTURE)
def feuille_surveillance_imprimer(request, patient_id):
    """LE DOCUMENT « FEUILLE DE SURVEILLANCE DES SIGNES VITAUX » (PDF).

    OUVERT AU MÉDECIN : imprimer fait partie de ce qu'il vient chercher ici.
    Le patient est cherché DANS SON PÉRIMÈTRE (`_patients_autorises`) — celui
    d'une autre succursale, ou celui d'un confrère pour un médecin, est
    introuvable, donc non imprimable.
    """
    from io import BytesIO

    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer, Table,
                                    TableStyle)

    patient = (_patients_autorises(request.user, session_active(request))
               .filter(id=patient_id).first())
    if patient is None:
        # Y compris pour un dossier d'une autre succursale, ou de confrère pour
        # un médecin : on ne dit pas au demandeur que le dossier existe ailleurs.
        return HttpResponse("Patient introuvable.", status=404)

    surcu = getattr(request.user, 'surcu', None)
    hospital_logo = identite_document(surcu)[2]
    mention = "FEUILLE DE SURVEILLANCE DES SIGNES VITAUX"

    buffer = BytesIO()
    # `marge_haute()` et non une valeur écrite ici : la marge se déduit de la
    # hauteur d'en-tête, réglée dans `rapport_theme`. La figer aurait remis le
    # titre sous le bandeau le jour où cette hauteur change.
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=1.5 * cm, leftMargin=1.5 * cm,
                            topMargin=marge_haute(), bottomMargin=3.2 * cm)
    width, height = A4
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name='ReportTitle', parent=styles['Heading1'], fontSize=14,
                              textColor=THEME_PRIMARY, alignment=TA_CENTER, spaceAfter=12))
    styles.add(ParagraphStyle(name='Cell', parent=styles['Normal'], fontSize=7.5))
    styles.add(ParagraphStyle(name='CellHead', parent=styles['Normal'], fontSize=7.5,
                              textColor=colors.white, fontName='Helvetica-Bold',
                              alignment=TA_CENTER))
    styles.add(ParagraphStyle(name='InfoLabel', parent=styles['Normal'], fontSize=9,
                              textColor=THEME_PRIMARY, fontName='Helvetica-Bold'))
    styles.add(ParagraphStyle(name='InfoValue', parent=styles['Normal'], fontSize=9))
    styles.add(ParagraphStyle(name='GroupeTitre', parent=styles['Normal'], fontSize=9,
                              textColor=THEME_PRIMARY, fontName='Helvetica-Bold',
                              spaceBefore=8, spaceAfter=4))

    # L'EN-TÊTE ET LE PIED VIENNENT DE `rapport_theme` : une seule définition
    # pour les neuf documents du projet. Ce module n'écrit plus ni bandeau, ni
    # position de logo, ni couleur de texte — les régler ici les aurait fait
    # diverger des huit autres.
    def header_footer(canvas, doc):
        dessiner_entete_et_pied(canvas, doc, surcu, logo=hospital_logo,
                                mention=mention)

    elements = []
    elements.append(Paragraph("FEUILLE DE SURVEILLANCE DES SIGNES VITAUX",
                              styles['ReportTitle']))

    # --- Identité du patient (§10). Le NOM seul : le modèle n'a pas de prénom,
    # et l'inventer laisserait une colonne vide sur tous les dossiers.
    lit = _emplacement_lit(patient)
    # TÂCHE 104, §1 — LE MÊME TABLEAU D'IDENTITÉ QUE LES DEUX AUTRES RAPPORTS.
    # La disposition était propre à celui-ci (colonnes 2,2 / 6,3 / 2,2 / 7,3 et
    # un filet sous chaque ligne) ; elle est désormais celle du composant
    # partagé, donc identique à la fiche des examens et à celle des prescriptions.
    #
    # « N° PATIENT » REMPLACE « N° fiche » : le même numéro, sous le nom que
    # tous les écrans emploient.
    table_identite = tableau_identite([
        ('Nom:', patient.nom or '—'),
        ('Sexe:', patient.sexe_libelle or '—'),
        ('Né(e) le:', patient.date_nais or '—'),
        ('Âge:', _age_texte(patient.date_nais) or '—'),
        # CATÉGORIE DU PATIENT (tâche 105, §1) : la valeur ENREGISTRÉE dans le
        # référentiel `CategorieMalade`, « — » si elle n'est pas renseignée.
        ('Catégorie:', _categorie_texte(patient)),
        ('Lit:', lit or '—'),
        ('N° Patient:', _numero_fiche(patient)),
    ])
    elements.append(table_identite)
    elements.append(Spacer(1, 0.35 * cm))

    # --- Tableau chronologique (§11) : une section par consultation, les
    # mesures indépendantes à part. Toutes les mesures sont conservées.
    groupes = _groupes_chronologiques(patient)
    if not groupes:
        elements.append(Paragraph("Aucune mesure enregistrée pour ce patient.",
                                  styles['InfoValue']))
    for groupe in groupes:
        elements.append(Paragraph(groupe['libelle'], styles['GroupeTitre']))

        donnees = [[Paragraph(libelle, styles['CellHead']) for _, libelle in COLONNES]]
        for mesure in groupe['mesures']:
            donnees.append([Paragraph(_valeur(mesure, champ), styles['Cell'])
                            for champ, _ in COLONNES])

        # Les colonnes de saisie sont larges, celles d'identité étroites : la
        # signature prend la place d'une main.
        largeurs = [1.9 * cm, 1.3 * cm, 1.4 * cm, 1.9 * cm, 1.5 * cm,
                    1.5 * cm, 1.5 * cm, 3.4 * cm, 2.3 * cm, 2.0 * cm]
        table = Table(donnees, colWidths=largeurs, repeatRows=1)
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), THEME_PRIMARY),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('GRID', (0, 0), (-1, -1), 0.4, THEME_GRAY),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, THEME_LIGHT]),
        ]))
        elements.append(table)

    doc.build(elements, onFirstPage=header_footer, onLaterPages=header_footer)

    pdf = buffer.getvalue()
    buffer.close()
    reponse = HttpResponse(pdf, content_type='application/pdf')
    reponse['Content-Disposition'] = (
        'inline; filename="feuille_surveillance_%s.pdf"' % patient.id)
    return reponse


def _numero_fiche(patient):
    """Le numéro de fiche du dossier, tel qu'il vit sur le patient.

    Il est porté par `Patient.email`, champ historique détourné (voir
    `_numero_fiche_patient` dans `views.py`). ON N'EN GÉNÈRE PAS ICI : la
    fonction du projet en attribue un et l'ENREGISTRE, ce qui ferait écrire la
    base depuis un simple affichage — un rapport se contente de lire. Un champ
    qui porte une vraie adresse (il contient « @ ») n'est pas un numéro : on
    affiche un tiret plutôt que d'imprimer l'e-mail du patient en tête de
    document.
    """
    numero = (patient.email or '').strip()
    if not numero or '@' in numero:
        return '—'
    return numero
