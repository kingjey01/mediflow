# -*- coding: utf-8 -*-
"""RUBRIQUE RAPPORTS DES SERVICES HOSPITALIERS (tâche 160).

Un moteur commun, quatre services : Imagerie, Laboratoire, Prise en charge,
Réception. Chaque rapport est une LECTURE des opérations déjà enregistrées —
aucune écriture, aucun statut inventé, aucun champ ajouté pour alimenter un
chiffre.

Le registre `RAPPORTS` décrit les rapports proposés à chaque service. Les
constructeurs ci-dessous produisent, pour chacun, des cartes de synthèse, un
tableau détaillé et ses totaux. La page et le PDF lisent le MÊME résultat.
"""
from datetime import datetime, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, F, Q, Sum
from django.db.models.functions import Coalesce, TruncDate, TruncMonth, TruncWeek
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone

from gestionstock.models import Fmvts
from parametrage.models import succursales_accessibles

from .models import (Caisse, CategorieMalade, Consultation,
                     ConsommationAccessoire, ExamEffectuez,
                     MOTIFS_NON_REALISE, Passage, Patient,
                     RendezVous, ResultatPatient, ServiceSoin,
                     TransfertProduitService)

MOTIF_ANNULE = 'EXAMEN_ANNULE'

SERVICES = {
    'imagerie': {
        'code': 'IMAGERIE',
        'titre': 'Imagerie médicale',
        'postes': ('AFFECTATION_IMAGERIE', 'IMAGERIE'),
        'url': 'centremedical:rapports_imagerie',
        'fallback': 'centremedical:affectation_imagerie',
    },
    'laboratoire': {
        'code': 'LABORATOIRE',
        'titre': 'Laboratoire',
        'postes': ('LABORATOIRE',),
        'url': 'centremedical:rapports_laboratoire',
        'fallback': 'gestionstock:home',
    },
    'pec': {
        'code': 'PEC',
        'titre': 'Prise en charge',
        'postes': ('INFIRMIER',),
        'url': 'centremedical:rapports_pec',
        'fallback': 'centremedical:consultations_en_cours',
    },
    'reception': {
        'code': 'RECEPTION',
        'titre': 'Réception',
        'postes': ('RECEPTION',),
        'url': 'centremedical:rapports_reception',
        'fallback': 'centremedical:createpatient',
    },
}

RAPPORTS = {
    'imagerie': [
        ('examens', 'Examens demandés et réalisés',
         'Demandes, examens individuels, réalisés, en attente, annulés et taux.'),
        ('production', 'Production par catégorie',
         'Répartition par type d’examen et évolution par période.'),
        ('financier', 'Rapport financier',
         'Facturé, encaissé et impayé, en USD et en CDF.'),
        ('non_realises', 'Examens non réalisés',
         'En attente, retards et motifs enregistrés.'),
        ('personnel', 'Activité du personnel',
         'Réalisés par spécialiste et demandes par médecin prescripteur.'),
        ('evolution', 'Évolution de l’activité',
         'Comparaison journalière, hebdomadaire et mensuelle.'),
        ('mensuel_complet', 'Rapport mensuel complet',
         'Résumé, modalités, partenaires, prescripteurs, productivité et comparaison.'),
        ('mensuel_resume', 'Mensuel — Résumé exécutif',
         'Volumes, chiffre d’affaires, modalité, catégorie et prescripteur principaux.'),
        ('mensuel_modalites', 'Mensuel — Analyse par modalité',
         'Volume et chiffre d’affaires par modalité et statut financier.'),
        ('mensuel_partenaires', 'Mensuel — Performance par partenaire',
         'Volume et chiffre d’affaires par catégorie de patients.'),
        ('mensuel_prescripteurs', 'Mensuel — Performance par prescripteur',
         'Examens et chiffre d’affaires par médecin prescripteur.'),
        ('mensuel_productivite', 'Mensuel — Productivité médicale',
         'Protocoles ou analyses traités par professionnel.'),
        ('mensuel_comparatif', 'Mensuel — Comparatif sur trois mois',
         'Comparaison des trois derniers mois calendaires.'),
    ],
    'laboratoire': [
        ('examens', 'Examens demandés et réalisés',
         'Demandes, examens, réalisés, en attente, en cours et résultats disponibles.'),
        ('production', 'Production par catégorie',
         'Répartition par catégorie et type d’analyse.'),
        ('financier', 'Rapport financier',
         'Analyses facturées, encaissées et impayées, en USD et en CDF.'),
        ('attente', 'Résultats en attente',
         'Examens sans résultat et résultats en attente de validation.'),
        ('productivite', 'Productivité',
         'Analyses réalisées par technicien, catégorie et période.'),
        ('consommables', 'Consommables',
         'Quantités consommées et coûts lorsqu’ils sont suivis.'),
        ('mensuel_complet', 'Rapport mensuel complet',
         'Résumé, modalités, partenaires, prescripteurs, productivité et comparaison.'),
        ('mensuel_resume', 'Mensuel — Résumé exécutif',
         'Volumes, chiffre d’affaires, modalité, catégorie et prescripteur principaux.'),
        ('mensuel_modalites', 'Mensuel — Analyse par modalité',
         'Volume et chiffre d’affaires par modalité et statut financier.'),
        ('mensuel_partenaires', 'Mensuel — Performance par partenaire',
         'Volume et chiffre d’affaires par catégorie de patients.'),
        ('mensuel_prescripteurs', 'Mensuel — Performance par prescripteur',
         'Examens et chiffre d’affaires par médecin prescripteur.'),
        ('mensuel_productivite', 'Mensuel — Productivité médicale',
         'Protocoles ou analyses traités par professionnel.'),
        ('mensuel_comparatif', 'Mensuel — Comparatif sur trois mois',
         'Comparaison des trois derniers mois calendaires.'),
    ],
    'pec': [
        ('patients', 'Patients pris en charge',
         'Patients, dossiers traités, terminés et en cours.'),
        ('prestations', 'Prestations réalisées',
         'Soins, actes et accessoires consommés.'),
        ('consommations', 'Consommations',
         'Transferts, déclarations, validations et quantités restantes.'),
        ('financier', 'Rapport financier',
         'Encaissements et valeur des consommations, en USD et en CDF.'),
        ('activite', 'Activité par service et personnel',
         'Patients et prestations par agent et par service.'),
        ('attente', 'Dossiers en attente',
         'Prises en charge inachevées et suivis nécessaires.'),
    ],
    'reception': [
        ('frequentation', 'Fréquentation',
         'Passages, patients distincts, nouveaux et anciens.'),
        ('admissions', 'Admissions et orientations',
         'Patients orientés et répartition par destination.'),
        ('categories', 'Catégories de patients',
         'Internes, externes et catégories réellement enregistrées.'),
        ('rendez_vous', 'Rendez-vous',
         'Programmés, honorés, annulés et non honorés.'),
        ('delais', 'Délais d’attente',
         'Arrivée et création du dossier, lorsque les horodatages existent.'),
        ('activite', 'Activité des réceptionnistes',
         'Enregistrements, passages et orientations par agent.'),
    ],
}

LIBELLES_STATUT_EXAMEN = {
    'DEMANDE': 'Demandé', 'EN_COURS': 'En cours', 'REALISE': 'Réalisé',
}


# ---------------------------------------------------------------------------
# Filtres et périmètre
# ---------------------------------------------------------------------------

def _date(valeur):
    try:
        return datetime.strptime((valeur or '').strip(), '%Y-%m-%d').date()
    except (TypeError, ValueError):
        return None


def filtres(request):
    aujourdhui = timezone.localdate()
    debut = _date(request.GET.get('date_debut'))
    fin = _date(request.GET.get('date_fin'))
    if debut is None:
        debut = aujourdhui.replace(day=1)
    if fin is None:
        fin = aujourdhui
    if debut > fin:
        debut, fin = fin, debut
    origine = (request.GET.get('origine') or '').strip().upper()
    if origine not in ('INTERNE', 'EXTERNE'):
        origine = ''
    categorie = (request.GET.get('categorie') or '').strip()
    if categorie not in ('none', '') and not categorie.isdigit():
        categorie = ''
    return {
        'date_debut': debut, 'date_fin': fin,
        'origine': origine, 'categorie': categorie,
        'statut': (request.GET.get('statut') or '').strip().upper(),
        'service': (request.GET.get('service') or '').strip(),
        'agent': (request.GET.get('agent') or '').strip(),
    }


def _scope(qs, user, champ='sirccussal'):
    if getattr(user, 'surcu_id', None):
        return qs.filter(
            Q(**{champ + '__in': succursales_accessibles(user)})
            | Q(**{champ + '__isnull': True}))
    return qs


def _categorie(qs, f, prefixe='patient'):
    if not f['categorie']:
        return qs
    champ = '%s__categorie_malade' % prefixe
    if f['categorie'] == 'none':
        return qs.filter(**{champ + '__isnull': True})
    return qs.filter(**{champ + '_id': int(f['categorie'])})


def _categories(user):
    return (_scope(CategorieMalade.objects.all(), user)
            .exclude(designation__isnull=True).exclude(designation='')
            .order_by('designation'))


def _options_agents(user):
    """Agents réellement présents dans les opérations des quatre services."""
    from parametrage.models import CustomUser

    ids = set()
    perimetre = succursales_accessibles(user)
    for champ in ('user_id', 'infirmiere_id'):
        ids |= set(Passage.objects.filter(
            sirccussal__in=perimetre).values_list(champ, flat=True))
        ids |= set(Consultation.objects.filter(
            sirccussal__in=perimetre).values_list(champ, flat=True))
    for champ in ('user_id', 'validee_par_id'):
        ids |= set(ConsommationAccessoire.objects.filter(
            sirccussal__in=perimetre).values_list(champ, flat=True))
    for champ in ('user_id', 'valide_par_id'):
        ids |= set(ExamEffectuez.objects.filter(
            sirccussal__in=perimetre).values_list(champ, flat=True))
    ids |= set(ResultatPatient.objects.filter(
        sirccussal__in=perimetre).values_list('user_id', flat=True))
    ids.discard(None)
    return CustomUser.objects.filter(id__in=ids).order_by(
        'first_name', 'last_name', 'username')


def _libelle_categorie(patient):
    return patient.categorie_affichage if patient else 'Non renseignée'


def _periode(f):
    return '%s au %s' % (f['date_debut'].strftime('%d/%m/%Y'),
                         f['date_fin'].strftime('%d/%m/%Y'))


# ---------------------------------------------------------------------------
# Examens : imagerie et laboratoire
# ---------------------------------------------------------------------------

def _base_examens(user, famille):
    from .views import _filtrer_famille_examen, _filtrer_succursale_examens
    qs = ExamEffectuez.objects.select_related(
        'patient', 'examen', 'examen__type', 'patient__categorie_malade',
        'specialiste', 'user', 'valide_par').prefetch_related(
            'resultatpatient_set__user')
    qs = _filtrer_succursale_examens(qs, user)
    return _filtrer_famille_examen(qs, famille)


def _examens_filtres(user, famille, f):
    qs = _base_examens(user, famille)
    qs = _categorie(qs, f)
    if f['origine']:
        qs = qs.filter(origine=f['origine'])
    if f['statut']:
        qs = qs.filter(statut=f['statut'])
    if f['agent']:
        qs = qs.filter(
            Q(user_id=f['agent'])
            | Q(valide_par_id=f['agent'])
            | Q(specialiste__user_id=f['agent'])
            | Q(resultatpatient__user_id=f['agent'])).distinct()
    if f['service']:
        qs = qs.filter(consultation__service_soin_id=f['service'])
    return qs


def _caisse_examens(user, ids, debut, fin):
    qs = _scope(Caisse.objects.filter(
        type_operation='ENTREE', reference__examen_id__in=ids,
        date_op__gte=debut, date_op__lte=fin), user)
    return qs.aggregate(usd=Sum('montant_dollars'),
                        cdf=Sum('montant_francs'))


def _nb_demandes(qs):
    """Demandes GROUPÉES (codes distincts), sans perdre les lignes sans code."""
    codes = (qs.exclude(code__isnull=True).exclude(code='')
             .values('code').distinct().count())
    sans_code = qs.filter(Q(code__isnull=True) | Q(code='')).count()
    return codes + sans_code


def _rapport_examens(user, famille, code, f):
    base = _examens_filtres(user, famille, f)
    demandes = base.filter(created_at__date__gte=f['date_debut'],
                           created_at__date__lte=f['date_fin']).distinct()
    realisees = (base.filter(statut='REALISE', resultatpatient__isnull=False)
                 .annotate(_date_effective=Coalesce('date_validation',
                                                    'created_at'))
                 .filter(_date_effective__date__gte=f['date_debut'],
                         _date_effective__date__lte=f['date_fin'])
                 .exclude(motif_non_realise=MOTIF_ANNULE).distinct())
    attente = demandes.filter(statut__in=('DEMANDE', 'EN_COURS'),
                              resultatpatient__isnull=True)
    validation = (base.filter(statut='EN_COURS', resultatpatient__isnull=False,
                              resultatpatient__created_at__date__gte=f['date_debut'],
                              resultatpatient__created_at__date__lte=f['date_fin'])
                  .distinct())
    annules = base.filter(motif_non_realise=MOTIF_ANNULE).filter(
        Q(date_validation__date__gte=f['date_debut'],
          date_validation__date__lte=f['date_fin'])
        | Q(date_validation__isnull=True,
            created_at__date__gte=f['date_debut'],
            created_at__date__lte=f['date_fin'])).distinct()

    if code == 'examens':
        taux = (round(realisees.count() * 100.0 / demandes.count(), 1)
                if demandes.count() else 0)
        rows = []
        for e in demandes.order_by('-created_at', '-id')[:2000]:
            rows.append({
                'date': timezone.localtime(e.created_at).strftime('%d/%m/%Y')
                if e.created_at else '—',
                'patient': e.patient.nom if e.patient else '—',
                'categorie': _libelle_categorie(e.patient),
                'examen': e.examen.examen if e.examen else '—',
                'type': e.examen.type.designation
                if e.examen and e.examen.type else '—',
                'origine': e.get_origine_display(),
                'statut': LIBELLES_STATUT_EXAMEN.get(e.statut, e.statut),
                'realise': (timezone.localtime(e.date_validation)
                            .strftime('%d/%m/%Y') if e.date_validation else '—'),
            })
        return {
            'titre': 'Examens demandés et réalisés',
            'cards': [
                ('Demandes groupées', _nb_demandes(demandes)),
                ('Examens individuels', demandes.count()),
                ('Réalisés', realisees.count()),
                ('En attente', attente.count()),
                ('Annulés', annules.count()),
                ('Taux de réalisation', '%s %%' % taux),
            ],
            'columns': [('date', 'Date'), ('patient', 'Patient'),
                        ('categorie', 'Catégorie'), ('examen', 'Examen'),
                        ('type', 'Type'), ('origine', 'Origine'),
                        ('statut', 'Statut'), ('realise', 'Réalisé le')],
            'rows': rows,
        }

    if code == 'production':
        rows = []
        for ligne in (demandes.values('examen__type__designation',
                                      'examen__examen')
                      .annotate(n=Count('id', distinct=True))
                      .order_by('-n')):
            type_lib = ligne['examen__type__designation'] or 'Non classé'
            realise = realisees.filter(
                examen__type__designation=ligne['examen__type__designation'],
                examen__examen=ligne['examen__examen']).count()
            rows.append({'type': type_lib,
                         'examen': ligne['examen__examen'] or '—',
                         'demandes': ligne['n'],
                         'realises': realise})
        return {
            'titre': 'Production par catégorie',
            'cards': [('Types d’examen', len({r['type'] for r in rows})),
                      ('Examens distincts', len(rows)),
                      ('Demandes groupées', _nb_demandes(demandes)),
                      ('Examens individuels', demandes.count()),
                      ('Réalisés', realisees.count())],
            'columns': [('type', 'Type / catégorie'), ('examen', 'Examen'),
                        ('demandes', 'Demandés'), ('realises', 'Réalisés')],
            'rows': rows,
        }

    if code == 'financier':
        # LE RAPPORT FINANCIER PORTE SUR LES EXAMENS RÉELLEMENT RÉALISÉS.
        # Les lignes nominatives restent dans `rows` pour la DataTable de
        # l'écran ; `pdf_rows` est la version agrégée, sans patient.
        realisees_liste = list(
            realisees.select_related('patient', 'patient__categorie_malade',
                                     'examen').order_by('-created_at', '-id'))
        ids = [e.id for e in realisees_liste]

        # Encaissements réels : caisse reliée à l'examen. On agrège par examen
        # pour ne jamais compter deux fois une ligne.
        caisses = _scope(Caisse.objects.filter(
            type_operation='ENTREE', reference__examen_id__in=ids,
            date_op__gte=f['date_debut'],
            date_op__lte=f['date_fin']),
            user).select_related('reference')
        enc_par_examen = {}
        taux_par_examen = {}
        for caisse in caisses.order_by('date_mouvement'):
            eid = caisse.reference.examen_id if caisse.reference else None
            if not eid:
                continue
            enc = enc_par_examen.setdefault(eid, {'usd': 0.0, 'cdf': 0.0})
            enc['usd'] += float(caisse.montant_dollars or 0)
            enc['cdf'] += float(caisse.montant_francs or 0)
            if caisse.taux_jour is not None:
                taux_par_examen[eid] = float(caisse.taux_jour)

        rows = []
        categories = {}
        tot_fact_usd = tot_fact_cdf = 0.0
        tot_enc_usd = tot_enc_cdf = 0.0
        for e in realisees_liste:
            montant = float(e.prix_applique or 0)
            if montant <= 0 and e.examen and e.examen.prix is not None:
                montant = float(e.examen.prix or 0)
            devise = ((e.examen.devise if e.examen else 'USD') or 'USD').upper()
            taux = e.taux_applique or taux_par_examen.get(e.id) or 0
            if devise in ('FC', 'CDF'):
                fact_usd, fact_cdf = 0.0, montant
            else:
                fact_usd = montant
                fact_cdf = montant * float(taux) if taux else None
            enc = enc_par_examen.get(e.id, {'usd': 0.0, 'cdf': 0.0})
            enc_usd, enc_cdf = enc['usd'], enc['cdf']
            tot_fact_usd += fact_usd
            tot_fact_cdf += fact_cdf or 0
            tot_enc_usd += enc_usd
            tot_enc_cdf += enc_cdf
            categorie = _libelle_categorie(e.patient)
            cat = categories.setdefault(categorie, {
                'categorie': categorie, 'patients': set(), 'realises': 0,
                'facture_usd': 0.0, 'facture_cdf': 0.0,
                'encaisse_usd': 0.0, 'encaisse_cdf': 0.0,
                'cdf_indisponible': 0,
            })
            if e.patient_id:
                cat['patients'].add(e.patient_id)
            cat['realises'] += 1
            cat['facture_usd'] += fact_usd
            cat['facture_cdf'] += fact_cdf or 0
            cat['encaisse_usd'] += enc_usd
            cat['encaisse_cdf'] += enc_cdf
            if fact_cdf is None:
                cat['cdf_indisponible'] += 1
            rows.append({
                'date': (timezone.localtime(e._date_effective)
                         .strftime('%d/%m/%Y') if e._date_effective else '—'),
                'patient': e.patient.nom if e.patient else '—',
                'categorie': categorie,
                'examen': e.examen.examen if e.examen else '—',
                'devise': 'CDF' if devise in ('FC', 'CDF') else 'USD',
                'facture': '%.2f' % montant,
            })

        pdf_rows = []
        for cat in categories.values():
            cat['patients'] = len(cat['patients'])
            cat['impaye_usd'] = max(0, cat['facture_usd'] - cat['encaisse_usd'])
            cat['impaye_cdf'] = max(0, cat['facture_cdf'] - cat['encaisse_cdf'])
            pdf_rows.append(cat)
        pdf_rows.sort(key=lambda x: (-x['realises'], x['categorie']))
        pdf_rows.append({
            'categorie': 'TOTAL GÉNÉRAL',
            'patients': len({e.patient_id for e in realisees_liste
                             if e.patient_id}),
            'realises': len(realisees_liste),
            'facture_usd': tot_fact_usd,
            'facture_cdf': tot_fact_cdf,
            'encaisse_usd': tot_enc_usd,
            'encaisse_cdf': tot_enc_cdf,
            'impaye_usd': max(0, tot_fact_usd - tot_enc_usd),
            'impaye_cdf': max(0, tot_fact_cdf - tot_enc_cdf),
        })

        nb_patients = len({e.patient_id for e in realisees_liste if e.patient_id})
        cdf_inconnu = sum(c.get('cdf_indisponible', 0)
                          for c in categories.values())
        impaye_usd = max(0, tot_fact_usd - tot_enc_usd)
        impaye_cdf = max(0, tot_fact_cdf - tot_enc_cdf)
        return {
            'titre': 'Rapport financier',
            'cards': [
                ('Patients concernés', nb_patients),
                ('Examens réalisés', len(realisees_liste)),
                ('Facturé USD', '%.2f' % tot_fact_usd),
                ('Facturé CDF', '%.2f' % tot_fact_cdf),
                ('Encaissé USD', '%.2f' % tot_enc_usd),
                ('Encaissé CDF', '%.2f' % tot_enc_cdf),
                ('Impayé USD', '%.2f' % impaye_usd),
                ('Impayé CDF', '%.2f' % impaye_cdf),
            ],
            'columns': [('date', 'Date'), ('patient', 'Patient'),
                        ('categorie', 'Catégorie'), ('examen', 'Examen'),
                        ('devise', 'Devise'), ('facture', 'Facturé')],
            'rows': rows,
            'pdf_columns': [('categorie', 'Catégorie'),
                            ('patients', 'Patients'),
                            ('realises', 'Examens'),
                            ('facture_usd', 'Facturé USD'),
                            ('facture_cdf', 'Facturé CDF'),
                            ('encaisse_usd', 'Encaissé USD'),
                            ('encaisse_cdf', 'Encaissé CDF'),
                            ('impaye_usd', 'Impayé USD'),
                            ('impaye_cdf', 'Impayé CDF')],
            'pdf_rows': pdf_rows,
            'notes': [
                'Le PDF ne contient aucune liste nominative : uniquement les '
                'totaux et la répartition par catégorie de patients.',
                'Les montants facturés proviennent des examens réalisés et de '
                'leur prix applicable. Les encaissements proviennent de la '
                'caisse reliée à l’examen. USD et CDF ne sont jamais additionnés.',
            ] + (["%s examen(s) sans taux historique : le montant CDF est "
                  "signalé comme non disponible, jamais inventé." % cdf_inconnu]
                 if cdf_inconnu else []),
        }

    if code in ('non_realises', 'attente'):
        qs = attente
        if code == 'non_realises':
            qs = demandes.filter(statut__in=('DEMANDE', 'EN_COURS'))
        lignes = list(qs.order_by('created_at', 'id')[:2000])
        if code == 'non_realises':
            deja = {e.id for e in lignes}
            lignes += [e for e in annules.order_by('created_at', 'id')[:2000]
                       if e.id not in deja]
        if code == 'attente':
            deja = {e.id for e in lignes}
            lignes += [e for e in validation.order_by('created_at', 'id')[:2000]
                       if e.id not in deja]
        rows = []
        for e in lignes:
            jours = (timezone.localdate() - e.created_at.date()).days
            rows.append({
                'date': timezone.localtime(e.created_at).strftime('%d/%m/%Y')
                if e.created_at else '—',
                'patient': e.patient.nom if e.patient else '—',
                'examen': e.examen.examen if e.examen else '—',
                'statut': LIBELLES_STATUT_EXAMEN.get(e.statut, e.statut),
                'jours': jours,
                'motif': (dict(MOTIFS_NON_REALISE).get(e.motif_non_realise, '')
                          if e.motif_non_realise else '—'),
            })
        return {
            'titre': ('Examens non réalisés' if code == 'non_realises'
                      else 'Résultats en attente'),
            'cards': [('En attente', qs.count()),
                      ('Attente validation', validation.count()),
                      ('Ancienneté > 7 jours',
                       qs.filter(created_at__date__lt=(
                           timezone.localdate() - timedelta(days=7))).count())],
            'columns': [('date', 'Demandé le'), ('patient', 'Patient'),
                        ('examen', 'Examen'), ('statut', 'Statut'),
                        ('jours', 'Ancienneté (j)'), ('motif', 'Motif')],
            'rows': rows,
        }

    if code in ('personnel', 'productivite'):
        rows = []
        realises_par = {}
        for e in realisees:
            agent = (e.resultatpatient_set.first().user
                     if e.resultatpatient_set.exists() else e.valide_par)
            nom = (agent.get_full_name() or agent.username) if agent else '—'
            realises_par[nom] = realises_par.get(nom, 0) + 1
        for nom, n in sorted(realises_par.items(), key=lambda x: -x[1]):
            rows.append({'role': 'Réalisé par', 'agent': nom, 'n': n})
        demandes_par = {}
        for e in demandes:
            nom = ((e.user.get_full_name() or e.user.username)
                   if e.user else '—')
            demandes_par[nom] = demandes_par.get(nom, 0) + 1
        for nom, n in sorted(demandes_par.items(), key=lambda x: -x[1]):
            rows.append({'role': 'Demandé par', 'agent': nom, 'n': n})
        if code == 'productivite':
            for ligne in (realisees.values('patient__categorie_malade__designation',
                                           'patient__statut')
                          .annotate(n=Count('id', distinct=True))
                          .order_by('-n')):
                rows.append({
                    'role': 'Par catégorie',
                    'agent': (ligne['patient__categorie_malade__designation']
                              or ligne['patient__statut']
                              or 'Non renseignée'),
                    'n': ligne['n'],
                })
        return {
            'titre': ('Activité du personnel' if code == 'personnel'
                      else 'Productivité'),
            'cards': [('Agents réalisateurs', len(realises_par)),
                      ('Demandeurs', len(demandes_par)),
                      ('Réalisés', realisees.count())],
            'columns': [('role', 'Rôle'), ('agent', 'Agent'), ('n', 'Nombre')],
            'rows': rows,
        }

    if code == 'evolution':
        rows = []
        jours = {}
        for e in demandes:
            cle = e.created_at.date()
            jours.setdefault(cle, [0, 0])[0] += 1
        for e in realisees:
            cle = e.date_validation.date() if e.date_validation else None
            if cle:
                jours.setdefault(cle, [0, 0])[1] += 1
        for jour in sorted(jours):
            rows.append({'date': jour.strftime('%d/%m/%Y'),
                         'demandes': jours[jour][0],
                         'realises': jours[jour][1]})
        return {
            'titre': 'Évolution de l’activité',
            'cards': [('Jours actifs', len(rows)),
                      ('Demandes', demandes.count()),
                      ('Réalisés', realisees.count())],
            'columns': [('date', 'Date'), ('demandes', 'Demandés'),
                        ('realises', 'Réalisés')],
            'rows': rows,
        }

    if code == 'consommables':
        qs = _scope(ConsommationAccessoire.objects.filter(
            statut='VALIDEE', annulee=False,
            transfert__service__location=famille,
            date__date__gte=f['date_debut'],
            date__date__lte=f['date_fin']), user)
        rows = []
        for ligne in (qs.values('article__designation')
                      .annotate(qte=Sum('quantite_sortie'),
                                valeur=Sum(F('quantite_sortie')
                                           * F('article__prix_vente')))):
            rows.append({'article': ligne['article__designation'] or '—',
                         'qte': ligne['qte'] or 0,
                         'valeur': '%.2f' % float(ligne['valeur'] or 0)})
        return {
            'titre': 'Consommables',
            'cards': [('Lignes', len(rows)),
                      ('Quantité', sum(float(r['qte']) for r in rows))],
            'columns': [('article', 'Produit'), ('qte', 'Quantité sortie'),
                        ('valeur', 'Valeur USD')],
            'rows': rows,
        }

    return None


# ---------------------------------------------------------------------------
# Prise en charge
# ---------------------------------------------------------------------------

def _base_consultations(user, f):
    qs = _scope(Consultation.objects.filter(
        created_at__date__gte=f['date_debut'],
        created_at__date__lte=f['date_fin']).select_related(
            'patient', 'patient__categorie_malade', 'medecin', 'service_soin'),
        user)
    qs = _categorie(qs, f)
    if f['service']:
        qs = qs.filter(service_soin_id=f['service'])
    if f['agent']:
        qs = qs.filter(Q(user_id=f['agent']) | Q(infirmiere_id=f['agent']))
    return qs


def _rapport_pec(user, code, f):
    consultations = _base_consultations(user, f)
    passages = _scope(Passage.objects.filter(
        date_arrivee__gte=f['date_debut'],
        date_arrivee__lte=f['date_fin']).select_related(
            'patient', 'patient__categorie_malade', 'consultation',
            'consultation__service_soin', 'service_soin', 'user'), user)
    passages = _categorie(passages, f)
    if f['service']:
        passages = passages.filter(
            Q(service_soin_id=f['service'])
            | Q(consultation__service_soin_id=f['service']))
    if f['agent']:
        passages = passages.filter(user_id=f['agent'])

    if code == 'patients':
        rows = []
        for c in consultations.order_by('-created_at')[:2000]:
            rows.append({
                'patient': c.patient.nom if c.patient else '—',
                'categorie': _libelle_categorie(c.patient),
                'service': c.service_soin.designation if c.service_soin else '—',
                'statut': c.get_statut_display(),
                'date': timezone.localtime(c.created_at).strftime('%d/%m/%Y')
                if c.created_at else '—',
            })
        return {
            'titre': 'Patients pris en charge',
            'cards': [('Patients distincts',
                       consultations.values('patient_id').distinct().count()),
                      ('Dossiers', consultations.count()),
                      ('En cours', consultations.filter(statut='EN_COURS').count()),
                      ('Terminés', consultations.filter(statut='TERMINEE').count())],
            'columns': [('patient', 'Patient'), ('categorie', 'Catégorie'),
                        ('service', 'Service'), ('statut', 'Statut'),
                        ('date', 'Ouvert le')],
            'rows': rows,
        }

    if code == 'prestations':
        qs = _scope(ConsommationAccessoire.objects.filter(
            date__date__gte=f['date_debut'],
            date__date__lte=f['date_fin'], annulee=False).select_related(
                'article', 'patient', 'patient__categorie_malade',
                'transfert__service'), user)
        qs = _categorie(qs, f)
        rows = []
        for c in qs.order_by('-date')[:2000]:
            rows.append({
                'date': timezone.localtime(c.date).strftime('%d/%m/%Y')
                if c.date else '—',
                'patient': c.patient.nom if c.patient else '—',
                'categorie': _libelle_categorie(c.patient),
                'article': c.article.designation if c.article else '—',
                'qte': c.quantite,
                'sortie': c.quantite_sortie if c.quantite_sortie is not None else '—',
                'statut': c.get_statut_display(),
            })
        return {
            'titre': 'Prestations réalisées',
            'cards': [('Lignes', qs.count()),
                      ('Quantité déclarée',
                       qs.aggregate(t=Sum('quantite'))['t'] or 0),
                      ('Quantité sortie',
                       qs.aggregate(t=Sum('quantite_sortie'))['t'] or 0)],
            'columns': [('date', 'Date'), ('patient', 'Patient'),
                        ('categorie', 'Catégorie'), ('article', 'Produit'),
                        ('qte', 'Déclarée'), ('sortie', 'Sortie'),
                        ('statut', 'Statut')],
            'rows': rows,
        }

    if code == 'consommations':
        qs = _scope(TransfertProduitService.objects.filter(
            date_demande__date__gte=f['date_debut'],
            date_demande__date__lte=f['date_fin']).select_related(
                'article', 'service').prefetch_related('consommations'), user)
        rows = []
        for t in qs.order_by('-date_demande')[:2000]:
            rows.append({
                'date': timezone.localtime(t.date_demande).strftime('%d/%m/%Y')
                if t.date_demande else '—',
                'service': t.service.designation if t.service else '—',
                'produit': t.article.designation if t.article else '—',
                'demandee': t.quantite_demandee,
                'transferee': t.quantite_transferee,
                'declaree': t.quantite_consommee,
                'en_attente': t.quantite_consommee_en_attente,
                'validee': t.quantite_consommee_validee,
                'restante': t.quantite_restante,
                'statut': t.get_statut_display(),
            })
        return {
            'titre': 'Consommations',
            'cards': [('Transferts', qs.count()),
                      ('Transféré', qs.aggregate(t=Sum('quantite_transferee'))['t'] or 0)],
            'columns': [('date', 'Date'), ('service', 'Service'),
                        ('produit', 'Produit'), ('demandee', 'Demandée'),
                        ('transferee', 'Transférée'), ('declaree', 'Déclarée'),
                        ('en_attente', 'En attente'), ('validee', 'Validée'),
                        ('restante', 'Restante'), ('statut', 'Statut')],
            'rows': rows,
            'notes': ['Une consommation déclarée n’est pas une sortie de stock : '
                      'seule la validation par la pharmacie crée la sortie. '
                      'Les colonnes Déclarée, En attente et Validée restent '
                      'distinctes.'],
        }

    if code == 'financier':
        caisses = _scope(Caisse.objects.filter(
            date_op__gte=f['date_debut'], date_op__lte=f['date_fin'],
            type_operation='ENTREE').filter(
                Q(reference__consultation_id__in=consultations.values_list('id', flat=True))
                | Q(patient__in=consultations.values_list('patient_id', flat=True)))
            .select_related('patient', 'patient__categorie_malade'),
            user)
        usd = caisses.aggregate(t=Sum('montant_dollars'))['t'] or 0
        cdf = caisses.aggregate(t=Sum('montant_francs'))['t'] or 0
        consommations = _scope(ConsommationAccessoire.objects.filter(
            statut='VALIDEE', annulee=False,
            date__date__gte=f['date_debut'],
            date__date__lte=f['date_fin']), user)
        valeur = consommations.aggregate(
            t=Sum(F('quantite_sortie') * F('article__prix_vente')))['t'] or 0
        return {
            'titre': 'Rapport financier',
            'cards': [('Encaissé USD', '%.2f' % float(usd)),
                      ('Encaissé CDF', '%.2f' % float(cdf)),
                      ('Valeur consommations USD', '%.2f' % float(valeur))],
            'columns': [('date', 'Date'), ('patient', 'Patient'),
                        ('categorie', 'Catégorie'), ('type', 'Type'),
                        ('usd', 'USD'), ('cdf', 'CDF')],
            'rows': [{
                'date': timezone.localtime(c.date_mouvement).strftime('%d/%m/%Y'),
                'patient': c.patient.nom if c.patient else '—',
                'categorie': _libelle_categorie(c.patient),
                'type': c.get_type_operation_display(),
                'usd': '%.2f' % float(c.montant_dollars or 0),
                'cdf': '%.2f' % float(c.montant_francs or 0),
            } for c in caisses.order_by('-date_mouvement')[:2000]],
            'notes': ['Les encaissements sont ceux de la caisse reliés à une '
                      'consultation ou à un patient de la période. Le modèle ne '
                      'porte ni facture de prestation ni statut « impayé » '
                      'distinct : aucun montant facturé ou impayé n’est inventé. '
                      'La valeur des consommations validées est présentée à part.'],
        }

    if code == 'activite':
        rows = []
        for ligne in (passages.values('user__first_name', 'user__last_name',
                                      'user__username')
                      .annotate(n=Count('id', distinct=True)).order_by('-n')):
            nom = ('%s %s' % (ligne['user__first_name'] or '',
                              ligne['user__last_name'] or '')).strip()
            rows.append({'role': 'Passages', 'agent': nom or ligne['user__username'] or '—',
                         'n': ligne['n']})
        for ligne in (consultations.values('service_soin__designation')
                      .annotate(n=Count('id', distinct=True)).order_by('-n')):
            rows.append({'role': 'Dossiers / service',
                         'agent': ligne['service_soin__designation'] or 'Non renseigné',
                         'n': ligne['n']})
        return {
            'titre': 'Activité par service et personnel',
            'cards': [('Passages', passages.count()),
                      ('Dossiers', consultations.count()),
                      ('Services', consultations.values('service_soin_id').distinct().count())],
            'columns': [('role', 'Axe'), ('agent', 'Agent / service'),
                        ('n', 'Nombre')],
            'rows': rows,
        }

    if code == 'attente':
        dossiers = consultations.filter(statut='EN_COURS')
        transferts = _scope(TransfertProduitService.objects.filter(
            statut='DEMANDE'), user)
        consommations = _scope(ConsommationAccessoire.objects.filter(
            statut='EN_ATTENTE', annulee=False), user)
        rows = []
        for c in dossiers.order_by('created_at')[:2000]:
            rows.append({'type': 'Dossier en cours',
                         'patient': c.patient.nom if c.patient else '—',
                         'detail': c.service_soin.designation if c.service_soin else '—',
                         'date': timezone.localtime(c.created_at).strftime('%d/%m/%Y')})
        for t in transferts.order_by('date_demande')[:2000]:
            rows.append({'type': 'Transfert à valider',
                         'patient': '—',
                         'detail': '%s — %s' % (
                             t.article.designation if t.article else '—',
                             t.service.designation if t.service else '—'),
                         'date': timezone.localtime(t.date_demande).strftime('%d/%m/%Y')})
        for c in consommations.order_by('date')[:2000]:
            rows.append({'type': 'Consommation à valider',
                         'patient': c.patient.nom if c.patient else '—',
                         'detail': c.article.designation if c.article else '—',
                         'date': timezone.localtime(c.date).strftime('%d/%m/%Y')})
        return {
            'titre': 'Dossiers en attente',
            'cards': [('Dossiers en cours', dossiers.count()),
                      ('Transferts à valider', transferts.count()),
                      ('Consommations à valider', consommations.count())],
            'columns': [('type', 'Type'), ('patient', 'Patient'),
                        ('detail', 'Détail'), ('date', 'Date')],
            'rows': rows,
        }

    return None


# ---------------------------------------------------------------------------
# Réception
# ---------------------------------------------------------------------------

def _base_passages(user, f):
    qs = _scope(Passage.objects.filter(
        date_arrivee__gte=f['date_debut'],
        date_arrivee__lte=f['date_fin']).select_related(
            'patient', 'patient__categorie_malade', 'consultation',
            'consultation__service_soin', 'service_soin', 'motif', 'user'), user)
    qs = _categorie(qs, f)
    if f['service']:
        qs = qs.filter(Q(service_soin_id=f['service'])
                       | Q(consultation__service_soin_id=f['service']))
    if f['agent']:
        qs = qs.filter(user_id=f['agent'])
    return qs


def _rapport_reception(user, code, f):
    passages = _base_passages(user, f)

    if code == 'frequentation':
        patients = Patient.objects.filter(
            id__in=passages.values('patient_id'))
        nouveaux = patients.filter(
            created_at__date__gte=f['date_debut'],
            created_at__date__lte=f['date_fin']).count()
        rows = []
        for p in passages.values('date_arrivee').annotate(
                n=Count('id', distinct=True)).order_by('date_arrivee'):
            rows.append({'date': p['date_arrivee'].strftime('%d/%m/%Y'),
                         'passages': p['n']})
        return {
            'titre': 'Fréquentation',
            'cards': [('Passages', passages.count()),
                      ('Patients distincts',
                       passages.values('patient_id').distinct().count()),
                      ('Nouveaux patients', nouveaux),
                      ('Anciens patients',
                       max(0, passages.values('patient_id').distinct().count()
                           - nouveaux))],
            'columns': [('date', 'Date'), ('passages', 'Passages')],
            'rows': rows,
        }

    if code == 'admissions':
        rows = []
        for ligne in (passages.values('service_soin__designation',
                                      'consultation__service_soin__designation',
                                      'motif__designation')
                      .annotate(n=Count('id', distinct=True))
                      .order_by('-n')):
            destination = (ligne['service_soin__designation']
                           or ligne['consultation__service_soin__designation']
                           or 'Non renseigné')
            rows.append({'destination': destination,
                         'motif': ligne['motif__designation'] or '—',
                         'passages': ligne['n']})
        return {
            'titre': 'Admissions et orientations',
            'cards': [('Destinations',
                       passages.values('service_soin_id').distinct().count()),
                      ('Passages', passages.count())],
            'columns': [('destination', 'Destination'), ('motif', 'Motif'),
                        ('passages', 'Passages')],
            'rows': rows,
        }

    if code == 'categories':
        rows = []
        for ligne in (passages.values('patient__categorie_malade__designation',
                                      'patient__statut')
                      .annotate(n=Count('id', distinct=True)).order_by('-n')):
            rows.append({'categorie': (ligne['patient__categorie_malade__designation']
                                       or ligne['patient__statut']
                                       or 'Non renseignée'),
                         'passages': ligne['n']})
        return {
            'titre': 'Catégories de patients',
            'cards': [('Catégories', len(rows)),
                      ('Passages', passages.count())],
            'columns': [('categorie', 'Catégorie'), ('passages', 'Passages')],
            'rows': rows,
        }

    if code == 'rendez_vous':
        qs = _scope(RendezVous.objects.filter(
            date_rdv__gte=f['date_debut'],
            date_rdv__lte=f['date_fin']).select_related('patient', 'medecin'), user)
        rows = [{
            'date': r.date_rdv.strftime('%d/%m/%Y'),
            'heure': r.heure_rdv.strftime('%H:%M') if r.heure_rdv else '—',
            'patient': r.patient.nom if r.patient else '—',
            'medecin': r.medecin.Nom if r.medecin else '—',
            'statut': r.get_statut_display(),
        } for r in qs.order_by('date_rdv', 'heure_rdv')[:2000]]
        return {
            'titre': 'Rendez-vous',
            'cards': [('Programmés', qs.filter(statut='PLANIFIE').count()),
                      ('Honorés', qs.filter(statut='HONORE').count()),
                      ('Annulés', qs.filter(statut='ANNULE').count()),
                      ('Non honorés', qs.filter(statut='NON_HONORE').count())],
            'columns': [('date', 'Date'), ('heure', 'Heure'),
                        ('patient', 'Patient'), ('medecin', 'Médecin'),
                        ('statut', 'Statut')],
            'rows': rows,
        }

    if code == 'delais':
        rows = []
        for p in passages.exclude(heure_arrivee__isnull=True).order_by(
                'date_arrivee', 'heure_arrivee')[:2000]:
            arrivee = datetime.combine(p.date_arrivee, p.heure_arrivee)
            if timezone.is_naive(arrivee):
                arrivee = timezone.make_aware(arrivee)
            dossier = p.created_at
            if dossier and timezone.is_naive(dossier):
                dossier = timezone.make_aware(dossier)
            minutes = max(0, int((dossier - arrivee).total_seconds() / 60)) \
                if dossier else None
            rows.append({
                'date': p.date_arrivee.strftime('%d/%m/%Y'),
                'heure': p.heure_arrivee.strftime('%H:%M'),
                'patient': p.patient.nom if p.patient else '—',
                'minutes': minutes if minutes is not None else '—',
            })
        return {
            'titre': 'Délais d’attente',
            'cards': [('Passages horodatés', len(rows))],
            'columns': [('date', 'Date'), ('heure', 'Arrivée'),
                        ('patient', 'Patient'),
                        ('minutes', 'Arrivée → dossier (min)')],
            'rows': rows,
            'notes': ['Seuls l’heure d’arrivée et l’horodatage de création du '
                      'dossier existent. Aucun horodatage d’orientation ni de '
                      'passage au service suivant n’est inventé.'],
        }

    if code == 'activite':
        rows = []
        for ligne in (passages.values('user__first_name', 'user__last_name',
                                      'user__username')
                      .annotate(n=Count('id', distinct=True)).order_by('-n')):
            nom = ('%s %s' % (ligne['user__first_name'] or '',
                              ligne['user__last_name'] or '')).strip()
            rows.append({'agent': nom or ligne['user__username'] or '—',
                         'passages': ligne['n']})
        return {
            'titre': 'Activité des réceptionnistes',
            'cards': [('Agents', len(rows)), ('Passages', passages.count())],
            'columns': [('agent', 'Agent'), ('passages', 'Passages enregistrés')],
            'rows': rows,
        }

    return None


# ---------------------------------------------------------------------------
# Construction, PDF, vues
# ---------------------------------------------------------------------------

def construire(service, code, user, f):
    if service in ('imagerie', 'laboratoire'):
        return _rapport_examens(user, SERVICES[service]['code'], code, f)
    if service == 'pec':
        return _rapport_pec(user, code, f)
    if service == 'reception':
        return _rapport_reception(user, code, f)
    return None


def _autorise(request, service):
    from stock.contexts import session_active
    session = session_active(request)
    postes_services = {p for infos in SERVICES.values() for p in infos['postes']}
    # Si une session de service est ouverte, elle est la SEULE source de
    # vérité : un utilisateur connecté à l'Imagerie ne peut pas ouvrir les
    # rapports du Laboratoire en modifiant l'URL, même superviseur.
    if session in postes_services:
        return session in SERVICES[service]['postes']
    if request.user.is_superuser:
        return True
    if session in SERVICES[service]['postes']:
        return True
    from .models import Medecin
    return Medecin.objects.filter(user_id=request.user.id,
                                  superviseur=True).exists()


def _options(user):
    return {
        'categories': _categories(user),
        'agents': _options_agents(user),
        'services': ServiceSoin.objects.order_by('designation'),
    }


@login_required
def hub(request, service):
    if service not in SERVICES:
        return redirect('gestionstock:home')
    if not _autorise(request, service):
        messages.error(request, 'Cette rubrique est réservée au service %s.'
                       % SERVICES[service]['titre'])
        return redirect('gestionstock:home')
    return render(request, 'CentreMedical/rapports_hub.html', {
        'service': service,
        'service_info': SERVICES[service],
        'rapports': RAPPORTS[service],
        'filtres': filtres(request),
    })


@login_required
def rapport(request, service, code):
    if service not in SERVICES:
        return redirect('gestionstock:home')
    if not _autorise(request, service):
        messages.error(request, 'Cette rubrique est réservée au service %s.'
                       % SERVICES[service]['titre'])
        return redirect('gestionstock:home')
    if (service in ('imagerie', 'laboratoire')
            and code in __import__('CentreMedical.monthly_reports', fromlist=['CODES']).CODES):
        from .monthly_reports import CODES, construire_section
        ctx = construire_section(request.user, SERVICES[service]['code'], code,
                                 request.GET.get('mois'), request.GET)
        return render(request, 'monthly_report.html', {
            'service': service, 'service_info': SERVICES[service],
            'code': code, 'titre': CODES.get(code, code),
            'contexte': ctx, 'rapport': ctx,
            'mois': request.GET.get('mois') or '',
        })
    f = filtres(request)
    donnees = construire(service, code, request.user, f)
    if donnees is None:
        messages.error(request, 'Rapport inconnu.')
        return redirect(SERVICES[service]['url'])
    contexte = {
        'service': service,
        'service_info': SERVICES[service],
        'code': code,
        'filtres': f,
        'periode': _periode(f),
        'url_pdf': 'centremedical:rapport_service_pdf',
        **donnees,
        **_options(request.user),
    }
    return render(request, 'CentreMedical/rapport_service_detail.html', contexte)


@login_required
def rapport_pdf(request, service, code):
    if service not in SERVICES or not _autorise(request, service):
        return HttpResponse('Accès refusé.', status=403,
                            content_type='text/plain; charset=utf-8')
    if (service in ('imagerie', 'laboratoire')
            and code in __import__('CentreMedical.monthly_reports', fromlist=['CODES']).CODES):
        from .monthly_reports import CODES, construire_section, generer_pdf
        ctx = construire_section(request.user, SERVICES[service]['code'], code,
                                 request.GET.get('mois'), request.GET)
        pdf = generer_pdf(ctx, request, code)
        response = HttpResponse(pdf, content_type='application/pdf')
        response['Content-Disposition'] = 'inline; filename="rapport_mensuel_%s_%s.pdf"' % (service, code)
        return response
    f = filtres(request)
    donnees = construire(service, code, request.user, f)
    if donnees is None:
        return HttpResponse('Rapport inconnu.', status=404,
                            content_type='text/plain; charset=utf-8')
    from .rapport_theme import (dessiner_entete_et_pied, marge_haute,
                                styles_de_base)
    from .report_logo import logo_de
    from io import BytesIO
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    base = styles_de_base()
    titre = ParagraphStyle('HubTitre', parent=base['TitreDocument'],
                           fontSize=14, leading=17, alignment=TA_CENTER)
    meta = ParagraphStyle('HubMeta', parent=base['Normal'],
                          fontName='Helvetica', fontSize=8, leading=11)
    section = ParagraphStyle('HubSection', parent=base['SousTitre'],
                             fontSize=10, leading=13)
    petit = ParagraphStyle('HubPetit', parent=base['Normal'],
                           fontName='Helvetica', fontSize=7, leading=9)
    petit_b = ParagraphStyle('HubPetitB', parent=petit,
                             fontName='Helvetica-Bold')
    colonnes_pdf = donnees.get('pdf_columns') or donnees.get('columns') or []
    lignes_pdf = donnees.get('pdf_rows') if 'pdf_rows' in donnees else donnees.get('rows')
    # ORIENTATION SELON LES COLONNES RÉELLES DU DOCUMENT : 6 ou moins en
    # portrait, plus de 6 en paysage. Pour le financier, les colonnes du PDF
    # sont les colonnes agrégées, sans patient.
    pagesize = (landscape(A4) if len(colonnes_pdf) > 6 else A4)
    largeur = pagesize[0] - 2.4 * cm

    libelles_filtres = []
    if f['origine']:
        libelles_filtres.append('Origine : %s' % f['origine'].title())
    if f['categorie']:
        if f['categorie'] == 'none':
            libelles_filtres.append('Catégorie : non renseignée')
        else:
            categorie = CategorieMalade.objects.filter(
                id=f['categorie']).first()
            libelles_filtres.append('Catégorie : %s' % (
                categorie.designation if categorie else f['categorie']))
    if f['statut']:
        libelles_filtres.append('Statut : %s' % f['statut'])
    if f['service']:
        service_filtre = ServiceSoin.objects.filter(id=f['service']).first()
        libelles_filtres.append('Service : %s' % (
            service_filtre.designation if service_filtre else f['service']))
    if f['agent']:
        from parametrage.models import CustomUser
        agent = CustomUser.objects.filter(id=f['agent']).first()
        libelles_filtres.append('Agent : %s' % (
            (agent.get_full_name() or agent.username) if agent else f['agent']))

    story = [Paragraph(('%s — %s' % (SERVICES[service]['titre'],
                                     donnees['titre'])).upper(), titre),
             Spacer(1, 6),
             Paragraph('Service : <b>%s</b> — Période : <b>%s</b>'
                       % (SERVICES[service]['titre'], _periode(f)), meta),
             Paragraph('Filtres : <b>%s</b>' % (
                 escape(' | '.join(libelles_filtres) or 'Aucun filtre supplémentaire'),
             ), meta),
             Paragraph('Généré le %s par <b>%s</b>' % (
                 timezone.localtime().strftime('%d/%m/%Y à %H:%M'),
                 request.user.get_full_name() or request.user.username), meta),
             Spacer(1, 8), Paragraph('INDICATEURS', section)]
    cartes = donnees.get('cards') or []
    lignes = []
    for i in range(0, len(cartes), 3):
        ligne = []
        for label, valeur in cartes[i:i + 3]:
            ligne += [Paragraph(escape(str(label)), petit),
                      Paragraph(escape(str(valeur)), petit_b)]
        while len(ligne) < 6:
            ligne += [Paragraph('', petit), Paragraph('', petit)]
        lignes.append(ligne)
    if lignes:
        story.append(Table(lignes,
                           colWidths=[largeur * r for r in
                                      [0.22, 0.11, 0.22, 0.11, 0.22, 0.12]]))
    story.append(Spacer(1, 8))
    if donnees.get('notes'):
        for note in donnees['notes']:
            story.append(Paragraph(escape(note), petit))
        story.append(Spacer(1, 8))

    entetes = [Paragraph(escape(label), petit_b)
               for _cle, label in colonnes_pdf]
    corps = [entetes]
    for ligne in lignes_pdf or []:
        corps.append([Paragraph(escape(str(ligne.get(cle) or '—')), petit)
                      for cle, _label in colonnes_pdf])
    if not corps[1:]:
        corps.append([Paragraph('Aucune donnée pour ces filtres.', petit)] +
                     [Paragraph('', petit)] * (len(entetes) - 1))
    ratio = 1.0 / max(1, len(entetes))
    table = Table(corps, colWidths=[largeur * ratio] * len(entetes),
                  repeatRows=1)
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#DDE3EA')),
        ('GRID', (0, 0), (-1, -1), 0.35, colors.HexColor('#9AA5B1')),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
    ]))
    story.append(table)
    story.append(Spacer(1, 6))
    story.append(Paragraph('TOTAL : %s ligne(s)' % len(lignes_pdf or []),
                           petit_b))
    succursale = getattr(request.user, 'surcu', None)
    logo = logo_de(succursale)
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=pagesize,
                            leftMargin=1.2 * cm, rightMargin=1.2 * cm,
                            topMargin=marge_haute(), bottomMargin=3.4 * cm,
                            title=donnees['titre'],
                            author=request.user.get_full_name() or request.user.username)

    def entete_pied(canvas, document):
        dessiner_entete_et_pied(canvas, document, succursale, logo=logo,
                                mention='Rapport — %s' % SERVICES[service]['titre'])

    doc.build(story, onFirstPage=entete_pied, onLaterPages=entete_pied)
    pdf = buffer.getvalue()
    buffer.close()
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = (
        'inline; filename="rapport_%s_%s.pdf"' % (service, code))
    return response


@login_required
def rapport_excel(request, service, code):
    if service not in SERVICES or not _autorise(request, service):
        return HttpResponse('Accès refusé.', status=403,
                            content_type='text/plain; charset=utf-8')
    from .monthly_reports import CODES, construire_section, generer_excel
    if (service not in ('imagerie', 'laboratoire') or code not in CODES):
        return HttpResponse('Rapport inconnu.', status=404)
    ctx = construire_section(request.user, SERVICES[service]['code'], code,
                             request.GET.get('mois'), request.GET)
    contenu = generer_excel(ctx, request, code)
    response = HttpResponse(
        contenu,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = 'attachment; filename="rapport_mensuel_%s_%s.xlsx"' % (service, code)
    return response
