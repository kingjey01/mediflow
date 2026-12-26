# -*- coding: utf-8 -*-
"""STATISTIQUES DU MODULE MÉDECINE DU TRAVAIL (tâche 133).

PÉRIMÈTRE : les consultations de médecine du travail, restreintes au parcours
demandé (`aptitude`, `travail`) ou aux deux en vue globale. Le service peut être
porté par l'épisode OU par une venue. Les consultations classiques, leurs
passages et leurs examens n'entrent jamais dans ces chiffres.

TOUTES LES AGRÉGATIONS SONT FAITES PAR LA BASE (Django ORM / SQL). Aucune boucle
Python sur les lignes médicales : on ne rapatrie que des compteurs, des
regroupements et, pour l'âge, la liste `(patient_id, date_nais)` — `date_nais`
est un champ TEXTE, que PostgreSQL ne sait pas convertir de façon fiable.

LES CHIFFRES SONT DISTINCTS PAR NATURE :
  * travailleurs    : nombre de PATIENTS uniques ;
  * consultations   : nombre d'ÉPISODES ;
  * visites         : nombre de VENUES (`Passage`).
Un travailleur vu cinq fois compte pour 1 travailleur et 5 consultations.

PÉRIODE : chaque famille utilise SA date naturelle — consultation : `created_at`,
visite : `date_arrivee`, décision : `date_validation`. Une décision prise
aujourd'hui sur une consultation ouverte il y a deux mois compte donc dans la
période d'aujourd'hui, sans être perdue.
"""
from collections import Counter
from datetime import datetime, timedelta

from django.db.models import Count, Q
from django.db.models.functions import TruncMonth
from django.utils import timezone

from parametrage.models import filtrer_par_societe, succursales_accessibles

from .models import (APTITUDES, CategorieMalade, Consultation,
                     FicheAptitudePhysique, Medecin, MotifPassage, Patient,
                     Passage, est_medecin_superviseur,
                     filtrer_par_medecin_reference)
from .views import (CODE_SERVICE_APTITUDE, CODE_SERVICE_CONSULTATION_TRAVAIL,
                    _age_texte)

# Tranches d'âge : bornes INCLUSES, et une tranche « non renseigné ».
TRANCHES_AGE = (
    ('0-17', 'Moins de 18 ans', 0, 17),
    ('18-24', '18 – 24 ans', 18, 24),
    ('25-35', '25 – 35 ans', 25, 35),
    ('36-45', '36 – 45 ans', 36, 45),
    ('46-55', '46 – 55 ans', 46, 55),
    ('56-60', '56 – 60 ans', 56, 60),
    ('61-65', '61 – 65 ans', 61, 65),
    ('66+', '66 ans et plus', 66, 200),
)
TRANCHE_NON_RENSEIGNEE = 'nr'

SEXE_LIBELLES = {'M': 'Masculin', 'F': 'Féminin', '': 'Non renseigné'}
MOTIF_LIBELLE_AUTRE = 'Sans motif'
PERIODES_LIBELLES = {
    'jour': "Aujourd'hui",
    'semaine': 'Cette semaine',
    'mois': 'Ce mois',
    'annee': 'Cette année',
    'personnalise': 'Période personnalisée',
}

# Une réponse de liste ne doit jamais être illimitée.
TAILLE_LISTE_DEFAUT = 25
TAILLE_LISTE_MAX = 100


# ---------------------------------------------------------------------------
# Filtres
# ---------------------------------------------------------------------------

def _date_ou_none(valeur):
    """`AAAA-MM-JJ` -> date, sinon None. Paramètre jamais injecté en SQL brut."""
    try:
        return datetime.strptime((valeur or '').strip()[:10], '%Y-%m-%d').date()
    except (TypeError, ValueError):
        return None


def _periode(request):
    """(début, fin) selon `periode`, ou les dates personnalisées."""
    get = request.GET
    choix = (get.get('periode') or '').strip()
    aujourdhui = timezone.localdate()
    if choix == 'jour':
        return aujourdhui, aujourdhui
    if choix == 'semaine':
        return aujourdhui - timedelta(days=aujourdhui.weekday()), aujourdhui
    if choix == 'mois':
        return aujourdhui.replace(day=1), aujourdhui
    if choix == 'annee':
        return aujourdhui.replace(month=1, day=1), aujourdhui
    return _date_ou_none(get.get('date_debut')), _date_ou_none(get.get('date_fin'))


def _entier(valeur):
    try:
        return int((valeur or '').strip())
    except (TypeError, ValueError):
        return None


def lire_filtres(request):
    """Filtres validés. Un paramètre inconnu est IGNORÉ, jamais exécuté."""
    get = request.GET
    debut, fin = _periode(request)
    # Une période inversée est remise dans le bon sens plutôt que rejetée : le
    # formulaire peut envoyer les deux bornes dans n'importe quel ordre.
    if debut and fin and debut > fin:
        debut, fin = fin, debut
    decision = (get.get('decision') or '').strip()
    if decision and decision not in dict(APTITUDES):
        decision = ''
    sexe = (get.get('sexe') or '').strip().upper()
    if sexe not in ('M', 'F'):
        sexe = ''
    tranche = (get.get('age') or '').strip()
    if tranche and tranche not in dict((c, 1) for c, _, _, _ in TRANCHES_AGE):
        tranche = ''
    # STATUT (tâche 137, §2) — permet de comparer les statistiques à la FILE
    # OUVERTE de l'onglet Consultations. Vide = tous les statuts (historique).
    statut = (get.get('statut') or '').strip().upper()
    if statut not in ('EN_COURS', 'TERMINEE'):
        statut = ''
    # PARCOURS : contexte de l'interface Médecine du travail. Vide = tous.
    parcours = (get.get('parcours') or '').strip().lower()
    if parcours not in ('aptitude', 'travail'):
        parcours = ''
    return {
        'periode': (get.get('periode') or '').strip(),
        'debut': debut,
        'fin': fin,
        'categorie': _entier(get.get('categorie')),
        'lieu': _entier(get.get('lieu')),
        'sexe': sexe,
        'age': tranche,
        'profession': (get.get('profession') or '').strip()[:100],
        'motif': _entier(get.get('motif')),
        'decision': decision,
        'statut': statut,
        'parcours': parcours,
    }


# ---------------------------------------------------------------------------
# Ensembles de base
# ---------------------------------------------------------------------------

def perimetre_etendu(user):
    """Ce compte a-t-il une vue ÉTENDUE sur la médecine du travail ?

    RÈGLE DEMANDÉE : LE SUPERVISEUR N'A PAS DE PÉRIMÈTRE ÉTENDU. Contrairement
    à la lecture d'une fiche (`_peut_lire`), les statistiques restent limitées
    aux consultations réellement affectées. Seul un ADMINISTRATEUR GLOBAL qui
    n'est pas superviseur conserve la vue de toute la structure — la permission
    globale prévue par la tâche 137.
    """
    return bool(getattr(user, 'is_superuser', False)) and not est_medecin_superviseur(user)


def perimetre_aptitude(user, medecin=None, parcours=''):
    """LA BASE UNIQUE des consultations de médecine du travail visibles.

    `parcours` restreint à l'aptitude physique ou à la consultation médecine
    du travail ; vide = les deux (vue « Tous les parcours »).

    * administrateur global non-superviseur : toute la structure accessible ;
    * tout autre compte (superviseur compris) : uniquement les consultations
      dont il est le médecin de référence ;
    * compte sans fiche `Medecin` : aucun périmètre, jamais toute la structure.
    """
    qs = Consultation.objects.filter(
        sirccussal__in=succursales_accessibles(user))
    if not perimetre_etendu(user):
        if medecin is None:
            return qs.none()
        qs = filtrer_par_medecin_reference(qs, medecin.id)
    if parcours == 'aptitude':
        codes = [CODE_SERVICE_APTITUDE]
    elif parcours == 'travail':
        codes = [CODE_SERVICE_CONSULTATION_TRAVAIL]
    else:
        codes = [CODE_SERVICE_APTITUDE, CODE_SERVICE_CONSULTATION_TRAVAIL]
    return (qs.filter(Q(service_soin__code__in=codes)
                      | Q(passages__service_soin__code__in=codes))
            .distinct())


def consultations_aptitude(user, filtres):
    """Les consultations d'aptitude DU PÉRIMÈTRE, avec les filtres."""
    medecin = Medecin.objects.filter(user_id=user.id).first()
    qs = perimetre_aptitude(user, medecin, filtres.get('parcours', ''))
    if filtres.get('statut'):
        qs = qs.filter(statut=filtres['statut'])
    if filtres['categorie']:
        qs = qs.filter(patient__categorie_malade_id=filtres['categorie'])
    if filtres.get('lieu'):
        # Le lieu est VALIDÉ contre les succursales accessibles : un identifiant
        # forgé ne peut pas élargir le périmètre au-delà des droits du compte.
        lieux = set(succursales_accessibles(user).values_list('id', flat=True))
        if filtres['lieu'] in lieux:
            qs = qs.filter(sirccussal_id=filtres['lieu'])
    if filtres['sexe']:
        qs = qs.filter(patient__sexe=filtres['sexe'])
    if filtres['profession']:
        qs = qs.filter(patient__profession=filtres['profession'])
    if filtres['decision']:
        # La décision est celle de la FICHE VALIDÉE : une fiche non validée
        # n'est pas une décision médicale définitive.
        qs = qs.filter(aptitude_physique__date_validation__isnull=False,
                       aptitude_physique__aptitude=filtres['decision'])
    if filtres['age']:
        qs = _filtrer_age(qs, filtres['age'])
    return qs


def _age_annees(date_nais):
    """Âge en années, ou None. Réutilise `_age_texte` (source unique)."""
    texte = _age_texte(date_nais)
    if not texte:
        return None
    if texte == 'Nouveau-né' or texte.endswith('mois'):
        return 0
    try:
        return int(texte.split()[0])
    except (IndexError, ValueError):
        return None


def _filtrer_age(qs, tranche):
    """Filtre par tranche d'âge, en Python : `date_nais` est un champ texte.

    On ne rapatrie QUE deux colonnes (`patient_id`, `patient__date_nais`), et
    le filtre final reste un `patient_id__in` exécuté par la base.
    """
    bornes = next((t for t in TRANCHES_AGE if t[0] == tranche), None)
    if bornes is None:
        return qs
    _, _, mini, maxi = bornes
    retenus = set()
    lignes = (qs.values_list('patient_id', 'patient__date_nais')
                .distinct())
    for patient_id, date_nais in lignes:
        if patient_id is None:
            continue
        age = _age_annees(date_nais)
        if age is not None and mini <= age <= maxi:
            retenus.add(patient_id)
    return qs.filter(patient_id__in=retenus)


def _bornes(champ, debut, fin):
    q = Q()
    if debut:
        q &= Q(**{champ + '__gte': debut})
    if fin:
        q &= Q(**{champ + '__lte': fin})
    return q


def restreindre_periode(qs, debut, fin):
    """Consultations ayant une activité dans la période (ou créées dedans)."""
    if debut is None and fin is None:
        return qs
    return qs.filter(
        _bornes('created_at__date', debut, fin)
        | _bornes('passages__date_arrivee', debut, fin)
    ).distinct()


def passages_aptitude(qs_consultations, filtres):
    """Les VENUES du parcours sélectionné, filtrées par période et motif.

    Une visite n'est comptée que si son passage est rattaché au service du
    parcours — `APTITUDE_PHYSIQUE` ou `CONSULTATION_TRAVAIL`. En vue globale,
    les deux services sont acceptés.
    """
    parcours = filtres.get('parcours', '')
    if parcours == 'aptitude':
        codes = [CODE_SERVICE_APTITUDE]
    elif parcours == 'travail':
        codes = [CODE_SERVICE_CONSULTATION_TRAVAIL]
    else:
        codes = [CODE_SERVICE_APTITUDE, CODE_SERVICE_CONSULTATION_TRAVAIL]
    qs = (Passage.objects
          .filter(consultation__in=qs_consultations,
                  service_soin__code__in=codes))
    if filtres['debut']:
        qs = qs.filter(date_arrivee__gte=filtres['debut'])
    if filtres['fin']:
        qs = qs.filter(date_arrivee__lte=filtres['fin'])
    if filtres['motif']:
        qs = qs.filter(motif_id=filtres['motif'])
    return qs


def fiches_aptitude(qs_consultations):
    """TOUTES les fiches des consultations retenues, une par consultation.

    `FicheAptitudePhysique.consultation` est un `OneToOneField` : la base
    interdit deux fiches pour la même consultation, et cette requête ne peut
    donc pas produire de doublon. C'est la MÊME requête qui alimente la carte
    et la liste — leurs nombres ne peuvent pas diverger.
    """
    return (FicheAptitudePhysique.objects
            .filter(consultation__in=qs_consultations)
            .select_related('consultation', 'consultation__patient',
                            'consultation__medecin', 'valide_par')
            .prefetch_related('consultation__passages__medecin'))


def fiches_validees(qs_consultations, filtres):
    """Les FICHES VALIDÉES des consultations retenues (décision définitive)."""
    qs = FicheAptitudePhysique.objects.filter(
        consultation__in=qs_consultations,
        date_validation__isnull=False)
    if filtres['debut']:
        qs = qs.filter(date_validation__date__gte=filtres['debut'])
    if filtres['fin']:
        qs = qs.filter(date_validation__date__lte=filtres['fin'])
    if filtres['decision']:
        qs = qs.filter(aptitude=filtres['decision'])
    return qs


# ---------------------------------------------------------------------------
# Calculs
# ---------------------------------------------------------------------------

def _lignes_travailleurs(qs_periode):
    """Une ligne par travailleur : sexe, profession, catégorie, date de naissance."""
    return (qs_periode
            .values('patient_id', 'patient__sexe', 'patient__profession',
                    'patient__categorie_malade_id', 'patient__date_nais')
            .distinct())


def _repartition_age(lignes):
    compteur = Counter()
    for ligne in lignes:
        age = _age_annees(ligne['patient__date_nais'])
        if age is None:
            compteur[TRANCHE_NON_RENSEIGNEE] += 1
            continue
        for code, _libelle, mini, maxi in TRANCHES_AGE:
            if mini <= age <= maxi:
                compteur[code] += 1
                break
    resultat = [{'code': code, 'libelle': libelle, 'n': compteur.get(code, 0)}
                for code, libelle, _mini, _maxi in TRANCHES_AGE]
    resultat.append({'code': TRANCHE_NON_RENSEIGNEE,
                     'libelle': 'Non renseigné',
                     'n': compteur.get(TRANCHE_NON_RENSEIGNEE, 0)})
    return resultat


def _categories(user, lignes, qs_periode):
    """TOUTES les catégories de la société, y compris celles à zéro."""
    par_worker = Counter()
    for ligne in lignes:
        par_worker[ligne['patient__categorie_malade_id']] += 1
    consultations = dict(
        qs_periode.values('patient__categorie_malade_id')
        .annotate(n=Count('id', distinct=True))
        .values_list('patient__categorie_malade_id', 'n'))
    categories = (filtrer_par_societe(CategorieMalade.objects, user)
                  .order_by('designation'))
    return [{
        'id': categorie.id,
        'designation': (categorie.designation
                        or categorie.get_statut_display()
                        or 'Sans libellé'),
        'travailleurs': par_worker.get(categorie.id, 0),
        'consultations': consultations.get(categorie.id, 0),
    } for categorie in categories]


def _motifs(user, passages, parcours=''):
    """Les motifs RATTACHÉS À LA MÉDECINE DU TRAVAIL, compteurs à zéro compris.

    TÂCHE 142 — SEULS les motifs explicitement liés au service
    `APTITUDE_PHYSIQUE` sont proposés. Un motif générique (sans service) n'est
    plus rattaché à la médecine du travail.
    """
    if parcours == 'aptitude':
        codes = [CODE_SERVICE_APTITUDE]
    elif parcours == 'travail':
        codes = [CODE_SERVICE_CONSULTATION_TRAVAIL]
    else:
        codes = [CODE_SERVICE_APTITUDE, CODE_SERVICE_CONSULTATION_TRAVAIL]
    catalogue = list(filtrer_par_societe(MotifPassage.objects, user)
                     .filter(actif=True, services__code__in=codes)
                     .distinct().order_by('ordre', 'designation'))
    compteurs = {
        (ligne['motif_id'] or 0): ligne
        for ligne in (passages.values('motif_id')
                      .annotate(visites=Count('id', distinct=True),
                                travailleurs=Count('patient_id', distinct=True)))
    }
    resultat = []
    for motif in catalogue:
        ligne = compteurs.get(motif.id, {})
        resultat.append({
            'id': motif.id,
            'designation': (motif.designation or motif.code or 'Motif'),
            'visites': ligne.get('visites', 0),
            'travailleurs': ligne.get('travailleurs', 0),
        })
    # Les visites SANS motif restent visibles : les masquer ferait diverger le
    # total des visites de la somme des motifs.
    sans_motif = compteurs.get(0)
    if sans_motif:
        resultat.append({
            'id': 0,
            'designation': MOTIF_LIBELLE_AUTRE,
            'visites': sans_motif.get('visites', 0),
            'travailleurs': sans_motif.get('travailleurs', 0),
        })
    # Visites dont le motif n'appartient PAS au catalogue de la médecine du
    # travail (motif générique ou d'un autre service) : la visite reste une
    # visite du service, on la regroupe au lieu de la faire disparaître du
    # total. Les visites SANS motif sont déjà comptées ci-dessus.
    ids_catalogue = [motif.id for motif in catalogue]
    restants = (passages.exclude(motif_id__in=ids_catalogue)
                .exclude(motif_id__isnull=True)
                .aggregate(visites=Count('id', distinct=True),
                           travailleurs=Count('patient_id', distinct=True)))
    if restants['visites']:
        resultat.append({
            'id': -1,
            'designation': 'Autres motifs',
            'visites': restants['visites'],
            'travailleurs': restants['travailleurs'],
        })
    return resultat


def _evolution(passages, debut, fin):
    """Visites par mois. Sur 12 mois glissants quand aucune période n'est fixée."""
    qs = passages
    if debut is None and fin is None:
        premier = timezone.localdate().replace(day=1)
        for _ in range(11):
            premier = (premier - timedelta(days=1)).replace(day=1)
        qs = qs.filter(date_arrivee__gte=premier)
    lignes = (qs.annotate(mois=TruncMonth('date_arrivee'))
              .values('mois')
              .annotate(n=Count('id', distinct=True))
              .order_by('mois'))
    return [{'mois': ligne['mois'].strftime('%m/%Y') if ligne['mois'] else '—',
             'n': ligne['n']} for ligne in lignes]


def _resume_filtres(user, filtres):
    """Les filtres actifs, en clair — pour l'écran et pour le rapport imprimé."""
    lignes = []
    if filtres['debut'] or filtres['fin']:
        debut = filtres['debut'].strftime('%d/%m/%Y') if filtres['debut'] else '—'
        fin = filtres['fin'].strftime('%d/%m/%Y') if filtres['fin'] else '—'
        lignes.append('Période : du %s au %s' % (debut, fin))
    elif filtres['periode']:
        lignes.append('Période : %s' % PERIODES_LIBELLES.get(
            filtres['periode'], filtres['periode']))
    if filtres.get('lieu'):
        lieu = succursales_accessibles(user).filter(id=filtres['lieu']).first()
        if lieu is not None:
            lignes.append('Lieu : %s' % (lieu.designation or lieu.id))
    if filtres['categorie']:
        categorie = CategorieMalade.objects.filter(id=filtres['categorie']).first()
        if categorie is not None:
            lignes.append('Catégorie : %s' % (
                categorie.designation or categorie.get_statut_display()
                or 'Sans libellé'))
    if filtres['sexe']:
        lignes.append('Sexe : %s' % SEXE_LIBELLES.get(
            filtres['sexe'], filtres['sexe']))
    if filtres['age']:
        libelle = next((lib for code, lib, _mini, _maxi in TRANCHES_AGE
                        if code == filtres['age']), filtres['age'])
        lignes.append("Tranche d'âge : %s" % libelle)
    if filtres['profession']:
        lignes.append('Profession : %s' % filtres['profession'])
    if filtres['motif']:
        motif = MotifPassage.objects.filter(id=filtres['motif']).first()
        if motif is not None:
            lignes.append('Motif : %s' % (
                motif.designation or motif.code or 'Motif'))
    if filtres['decision']:
        lignes.append('Décision : %s' % dict(APTITUDES).get(
            filtres['decision'], filtres['decision']))
    if filtres.get('statut'):
        lignes.append('Statut : %s' % (
            'En cours' if filtres['statut'] == 'EN_COURS' else 'Terminées'))
    if filtres.get('parcours') == 'aptitude':
        lignes.append('Parcours : Aptitude physique')
    elif filtres.get('parcours') == 'travail':
        lignes.append('Parcours : Consultation médecine du travail')
    return lignes or ["Aucun filtre : tout l'historique accessible."]


def statistiques(request):
    """Le dictionnaire complet envoyé à l'écran (une seule réponse)."""
    user = request.user
    filtres = lire_filtres(request)
    base = consultations_aptitude(user, filtres)
    periode = restreindre_periode(base, filtres['debut'], filtres['fin'])
    passages = passages_aptitude(periode, filtres)
    fiches = fiches_validees(periode, filtres)

    lignes = list(_lignes_travailleurs(periode))
    travailleurs = len({ligne['patient_id'] for ligne in lignes
                        if ligne['patient_id'] is not None})
    # LA CARTE « FICHES » ET LA LISTE utilisent cette même requête.
    toutes_fiches = fiches_aptitude(periode)

    # Décisions : une requête, quatre compteurs. Seules les fiches VALIDÉES.
    par_decision = {code: 0 for code, _libelle in APTITUDES}
    for ligne in (fiches.values('aptitude')
                  .annotate(n=Count('consultation__patient', distinct=True))):
        if ligne['aptitude'] in par_decision:
            par_decision[ligne['aptitude']] = ligne['n']
    decisions = [{'code': code, 'libelle': libelle,
                  'travailleurs': par_decision.get(code, 0)}
                 for code, libelle in APTITUDES]

    sexe = Counter()
    professions = Counter()
    for ligne in lignes:
        sexe[ligne['patient__sexe'] or ''] += 1
        professions[ligne['patient__profession'] or 'Non renseigné'] += 1

    return {
        'filtres': {
            'debut': filtres['debut'].isoformat() if filtres['debut'] else '',
            'fin': filtres['fin'].isoformat() if filtres['fin'] else '',
        },
        'portee': ('Périmètre étendu : toute la structure (administrateur)'
                   if perimetre_etendu(user)
                   else 'Périmètre : mes consultations affectées'),
        'resume_filtres': _resume_filtres(user, filtres),
        'decisions': decisions,
        'categories': _categories(user, lignes, periode),
        'effectifs': {
            'travailleurs': travailleurs,
            # UNE AFFECTATION = une consultation affectée au médecin.
            'affectations': periode.count(),
            # TÂCHE 139 — LA CARTE COMPTE DES FICHES, PAS DES CONSULTATIONS.
            'fiches': toutes_fiches.count(),
            # Conservé pour les indicateurs internes.
            'consultations': periode.count(),
            'visites': passages.count(),
        },
        'sexe': [{'code': code, 'libelle': libelle,
                  'n': sexe.get(code, 0)}
                 for code, libelle in (('M', 'Masculin'), ('F', 'Féminin'),
                                       ('', 'Non renseigné'))],
        'ages': _repartition_age(lignes),
        'professions': [{'profession': nom, 'n': n}
                        for nom, n in sorted(professions.items(),
                                             key=lambda item: (-item[1], item[0]))],
        'motifs': _motifs(user, passages, filtres.get('parcours', '')),
        'evolution': _evolution(passages, filtres['debut'], filtres['fin']),
    }


# ---------------------------------------------------------------------------
# Options des filtres
# ---------------------------------------------------------------------------

def options_filtres(user, parcours=''):
    """Les valeurs proposées dans les listes déroulantes."""
    base = consultations_aptitude(user, {
        'periode': '', 'debut': None, 'fin': None, 'categorie': None,
        'lieu': None, 'sexe': '', 'age': '', 'profession': '', 'motif': None,
        'decision': '', 'statut': '', 'parcours': parcours})
    if parcours == 'aptitude':
        codes = [CODE_SERVICE_APTITUDE]
    elif parcours == 'travail':
        codes = [CODE_SERVICE_CONSULTATION_TRAVAIL]
    else:
        codes = [CODE_SERVICE_APTITUDE, CODE_SERVICE_CONSULTATION_TRAVAIL]
    motifs = (filtrer_par_societe(MotifPassage.objects, user)
              .filter(actif=True, services__code__in=codes)
              .distinct().order_by('ordre', 'designation'))
    professions = sorted({
        p for p in base.values_list('patient__profession', flat=True) if p})
    return {
        'lieux': [
            {'id': lieu.id,
             'designation': lieu.designation or str(lieu.id)}
            for lieu in succursales_accessibles(user).order_by('designation')],
        'categories': [
            {'id': categorie.id,
             'designation': (categorie.designation
                             or categorie.get_statut_display()
                             or 'Sans libellé')}
            for categorie in filtrer_par_societe(CategorieMalade.objects, user)
                                    .order_by('designation')],
        'motifs': [
            {'id': motif.id,
             'designation': (motif.designation or motif.code or 'Motif')}
            for motif in motifs],
        'professions': professions,
        'ages': [{'code': code, 'libelle': libelle}
                 for code, libelle, _mini, _maxi in TRANCHES_AGE],
        'decisions': [{'code': code, 'libelle': libelle}
                      for code, libelle in APTITUDES],
        'sexes': [{'code': 'M', 'libelle': 'Masculin'},
                  {'code': 'F', 'libelle': 'Féminin'}],
    }


# ---------------------------------------------------------------------------
# Listes détaillées — une seule requête, trois lectures
# ---------------------------------------------------------------------------
# `_requete_liste` est LA source commune : la fenêtre DataTable, la version
# paginée historique et l'impression l'utilisent toutes. Les trois listes
# affichent donc exactement les mêmes lignes pour les mêmes filtres.

# TÂCHE 139 — LA TROISIÈME LISTE EST CELLE DES FICHES, PAS DES CONSULTATIONS.
# `consultations` reste accepté comme ALIAS pour les URL déjà ouvertes.
TYPES_LISTE = ('travailleurs', 'affectations', 'fiches', 'visites')

LIBELLES_LISTE = {
    'travailleurs': 'Travailleurs',
    'affectations': 'Affectations',
    'fiches': 'Fiches de consultation',
    'visites': 'Visites médicales',
}

# Colonnes de l'impression : mêmes libellés et mêmes champs que le DataTable.
COLONNES_LISTE = {
    'travailleurs': (
        ('nom', 'Nom'),
        ('sexe', 'Sexe'),
        ('age', 'Âge'),
        ('categorie', 'Catégorie'),
        ('profession', 'Profession'),
    ),
    # UNE LIGNE PAR AFFECTATION = une consultation affectée au médecin.
    'affectations': (
        ('date', 'Date'),
        ('patient', 'Patient'),
        ('numeFiche', 'N° dossier'),
        ('medecin', 'Médecin'),
        ('statut', 'Statut'),
        ('decision', 'Décision'),
    ),
    'fiches': (
        ('date', 'Date'),
        ('patient', 'Patient'),
        ('numeFiche', 'N° dossier'),
        ('medecin', 'Médecin'),
        ('statut', 'Statut de la fiche'),
        ('decision', 'Décision'),
    ),
    'visites': (
        ('date', 'Date'),
        ('heure', 'Heure'),
        ('patient', 'Patient'),
        ('motif', 'Motif'),
        ('medecin', 'Médecin'),
    ),
}

# Tri serveur du DataTable : index de colonne -> champ ORM.
TRI_LISTE = {
    'travailleurs': {
        0: 'nom', 1: 'sexe', 3: 'categorie__designation', 4: 'profession',
    },
    'affectations': {
        0: 'created_at', 1: 'patient__nom', 2: 'numeFiche',
        3: 'medecin__Nom', 4: 'statut', 5: 'aptitude_physique__aptitude',
    },
    'fiches': {
        0: 'created_at', 1: 'consultation__patient__nom',
        2: 'consultation__numeFiche', 3: 'consultation__medecin__Nom',
        4: 'date_validation', 5: 'aptitude',
    },
    'visites': {
        0: 'date_arrivee', 1: 'heure_arrivee', 2: 'patient__nom',
        3: 'motif__designation', 4: 'medecin__Nom',
    },
}


def normaliser_type_liste(valeur):
    """Type de liste validé ; `consultations` est l'ancien nom des affectations."""
    valeur = (valeur or 'travailleurs').strip()
    if valeur == 'consultations':
        valeur = 'affectations'
    return valeur if valeur in TYPES_LISTE else 'travailleurs'


def _type_liste(request):
    return normaliser_type_liste(request.GET.get('type'))


def _ordre(request, type_liste):
    """Champ de tri demandé par DataTables, ou `None` (ordre par défaut)."""
    colonne = _entier(request.GET.get('order[0][column]'))
    champ = TRI_LISTE.get(type_liste, {}).get(colonne)
    if not champ:
        return None
    direction = (request.GET.get('order[0][dir]') or 'asc').lower()
    return ('-' if direction == 'desc' else '') + champ


def _recherche(request):
    """Terme de recherche, qu'il vienne du DataTable ou de l'ancien écran."""
    return (request.GET.get('q') or request.GET.get('search[value]') or ''
            ).strip()[:100]


def _requete_liste(user, filtres, type_liste, recherche=''):
    """Le queryset de la liste demandée, filtré et cherché CÔTÉ SERVEUR."""
    base = consultations_aptitude(user, filtres)
    periode = restreindre_periode(base, filtres['debut'], filtres['fin'])

    if type_liste == 'affectations':
        # UNE AFFECTATION = une consultation affectée au médecin connecté.
        qs = (periode
              .select_related('patient', 'medecin', 'aptitude_physique')
              .prefetch_related('passages__medecin')
              .order_by('-created_at', '-id'))
        if recherche:
            qs = qs.filter(Q(patient__nom__icontains=recherche)
                           | Q(numeFiche__icontains=recherche))
        return qs

    if type_liste == 'fiches':
        qs = fiches_aptitude(periode).order_by('-created_at', '-id')
        if recherche:
            qs = qs.filter(
                Q(consultation__patient__nom__icontains=recherche)
                | Q(consultation__numeFiche__icontains=recherche))
        return qs

    if type_liste == 'visites':
        qs = (passages_aptitude(periode, filtres)
              .select_related('patient', 'motif', 'medecin')
              .order_by('-date_arrivee', '-id'))
        if recherche:
            qs = qs.filter(Q(patient__nom__icontains=recherche)
                           | Q(motif__designation__icontains=recherche))
        return qs

    identifiants = [ligne['patient_id'] for ligne in _lignes_travailleurs(periode)
                    if ligne['patient_id'] is not None]
    qs = (Patient.objects.filter(id__in=identifiants)
          .select_related('categorie_malade')
          .order_by('nom', 'id'))
    if recherche:
        qs = qs.filter(Q(nom__icontains=recherche)
                       | Q(profession__icontains=recherche))
    return qs


def _serialiser_liste(type_liste, lignes):
    """Une ligne de liste, dans la forme attendue par le DataTable et le PDF."""
    if type_liste == 'affectations':
        return [{
            'id': consultation.id,
            'date': consultation.created_at.strftime('%d/%m/%Y %H:%M')
                    if consultation.created_at else '—',
            'patient': (consultation.patient.nom
                        if consultation.patient else '—'),
            'numeFiche': consultation.numeFiche or '—',
            'medecin': (consultation.medecin_du_jour.Nom
                        if consultation.medecin_du_jour else '—'),
            'statut': consultation.get_statut_display(),
            'decision': (
                (consultation.aptitude_physique.get_aptitude_display()
                 if consultation.aptitude_physique.parcours != 'TRAVAIL'
                 else consultation.aptitude_physique.decision_travail)
                if getattr(consultation, 'aptitude_physique', None)
                else '—') or '—',
        } for consultation in lignes]

    if type_liste == 'fiches':
        return [{
            'id': fiche.id,
            'date': fiche.created_at.strftime('%d/%m/%Y %H:%M')
                    if fiche.created_at else '—',
            'patient': (fiche.consultation.patient.nom
                        if fiche.consultation.patient else '—'),
            'numeFiche': (fiche.consultation.numeFiche
                          or fiche.consultation_id),
            'medecin': (fiche.consultation.medecin_du_jour.Nom
                        if fiche.consultation.medecin_du_jour else '—'),
            'statut': ('Validée le '
                       + fiche.date_validation.strftime('%d/%m/%Y %H:%M'))
                      if fiche.date_validation else 'Non validée',
            'decision': ((fiche.get_aptitude_display()
                          if fiche.parcours != 'TRAVAIL'
                          else fiche.decision_travail) or '—'),
        } for fiche in lignes]

    if type_liste == 'visites':
        return [{
            'id': passage.id,
            'date': passage.date_arrivee.strftime('%d/%m/%Y')
                    if passage.date_arrivee else '—',
            'heure': (passage.heure_arrivee.strftime('%H:%M')
                      if passage.heure_arrivee else '—'),
            'patient': passage.patient.nom if passage.patient else '—',
            'motif': (passage.motif.designation
                      if passage.motif else '—'),
            'medecin': passage.medecin.Nom if passage.medecin else '—',
        } for passage in lignes]

    return [{
        'id': patient.id,
        'nom': patient.nom or '—',
        'sexe': patient.sexe_libelle or '—',
        'age': _age_texte(patient.date_nais) or '—',
        'categorie': (patient.categorie_malade.designation
                      if patient.categorie_malade else '—'),
        'profession': patient.profession or '—',
    } for patient in lignes]


def _paginer(qs, request):
    page = max(1, _entier(request.GET.get('page')) or 1)
    taille = _entier(request.GET.get('taille')) or TAILLE_LISTE_DEFAUT
    taille = max(1, min(taille, TAILLE_LISTE_MAX))
    total = qs.count()
    debut = (page - 1) * taille
    return qs[debut:debut + taille], {
        'page': page,
        'taille': taille,
        'total': total,
        'pages': (total + taille - 1) // taille if total else 0,
    }


def liste_detaillee(request):
    """`type=travailleurs|fiches|visites`, filtré et paginé."""
    type_liste = _type_liste(request)
    filtres = lire_filtres(request)
    qs = _requete_liste(request.user, filtres, type_liste, _recherche(request))
    page, pagination = _paginer(qs, request)
    return {'type': type_liste, 'pagination': pagination,
            'items': _serialiser_liste(type_liste, page)}


def liste_datatable(request):
    """Réponse au format DataTables (server-side : tri, recherche, pagination).

    L'impression utilise `lignes_liste_complete` : elle porte donc sur TOUS les
    résultats filtrés, pas seulement la page visible.
    """
    type_liste = _type_liste(request)
    filtres = lire_filtres(request)
    qs = _requete_liste(request.user, filtres, type_liste, _recherche(request))
    ordre = _ordre(request, type_liste)
    if ordre:
        qs = qs.order_by(ordre)
    total = qs.count()
    draw = _entier(request.GET.get('draw')) or 0
    debut = max(0, _entier(request.GET.get('start')) or 0)
    taille = _entier(request.GET.get('length'))
    if taille is None or taille <= 0:
        taille = TAILLE_LISTE_DEFAUT
    taille = max(1, min(taille, TAILLE_LISTE_MAX))
    page = qs[debut:debut + taille]
    return {
        'draw': draw,
        'recordsTotal': total,
        'recordsFiltered': total,
        'data': _serialiser_liste(type_liste, page),
    }


def lignes_liste_complete(request, type_liste):
    """TOUTES les lignes de la liste, sans pagination — pour l'impression."""
    type_liste = _type_liste(request)
    filtres = lire_filtres(request)
    qs = _requete_liste(request.user, filtres, type_liste, _recherche(request))
    return _serialiser_liste(type_liste, qs.iterator())


def contexte_liste(request):
    """Périmètre et filtres actifs, affichés en tête du rapport imprimé."""
    filtres = lire_filtres(request)
    return {
        'portee': ('Périmètre étendu : toute la structure (administrateur)'
                   if perimetre_etendu(request.user)
                   else 'Périmètre : mes consultations affectées'),
        'resume_filtres': _resume_filtres(request.user, filtres),
        'recherche': _recherche(request),
    }
