# -*- coding: utf-8 -*-
"""Rapports mensuels agrégés Imagerie / Laboratoire (ApexMed / Mediflow)."""
from datetime import date
from django.db.models import Count, Q, Sum
from django.db.models.functions import Coalesce
from django.http import HttpResponse
from django.utils import timezone

from .models import Caisse
from .service_reports import (_annotate_prix, _base_examens,
                              _libelle_categorie)
from .taux_change import montant_cdf, taux_change_contexte

MOIS_FR = ('janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet',
           'août', 'septembre', 'octobre', 'novembre', 'décembre')
SECTIONS = (
    ('resume', 'Résumé exécutif'),
    ('modalites', 'Analyse de l’activité par modalité'),
    ('partenaires', 'Performance mensuelle par partenaire'),
    ('prescripteurs', 'Performance mensuelle par médecin prescripteur'),
    ('productivite', 'Productivité médicale'),
    ('comparatif', 'Tableau comparatif des performances sur trois mois'),
)
CODES = {
    'mensuel_complet': 'Rapport mensuel complet',
    'mensuel_resume': 'Résumé exécutif',
    'mensuel_modalites': 'Analyse de l’activité par modalité',
    'mensuel_partenaires': 'Performance mensuelle par partenaire',
    'mensuel_prescripteurs': 'Performance mensuelle par médecin prescripteur',
    'mensuel_productivite': 'Productivité médicale',
    'mensuel_comparatif': 'Tableau comparatif des performances sur trois mois',
}


def _bornes(annee, mois):
    debut = date(annee, mois, 1)
    if mois == 12:
        fin = date(annee + 1, 1, 1)
    else:
        fin = date(annee, mois + 1, 1)
    return debut, fin


def mois_calendaires(mois=None):
    if mois:
        try:
            annee, numero = [int(x) for x in str(mois).split('-', 1)]
            courant = date(annee, numero, 1)
        except (TypeError, ValueError):
            courant = timezone.localdate().replace(day=1)
    else:
        courant = timezone.localdate().replace(day=1)
    mois_list = []
    annee, numero = courant.year, courant.month
    for _ in range(3):
        debut, fin = _bornes(annee, numero)
        mois_list.append({
            'key': '%04d-%02d' % (annee, numero),
            'label': '%s %s' % (MOIS_FR[numero - 1].capitalize(), annee),
            'debut': debut, 'fin': fin,
        })
        if numero == 1:
            annee, numero = annee - 1, 12
        else:
            numero -= 1
    return mois_list


def _cdf_str(usd, cdf, taux_info):
    v = montant_cdf(usd, cdf, taux_info)
    return 'CDF indisponible' if v is None else '%.2f' % v


def _nom_user(u):
    if u is None:
        return '—'
    return ((getattr(u, 'get_full_name', lambda: '')() or '').strip()
            or getattr(u, 'username', '') or '—')


def _nom_medecin(m):
    if m is None:
        return '—'
    return getattr(m, 'Nom', None) or '—'


def _filtre_base(user, famille, params=None):
    qs = _base_examens(user, famille)
    params = params or {}
    origine = (params.get('origine') or '').strip().upper()
    if origine in ('INTERNE', 'EXTERNE'):
        qs = qs.filter(origine=origine)
    categorie = (params.get('categorie') or '').strip()
    if categorie and categorie != 'none' and categorie.isdigit():
        qs = qs.filter(patient__categorie_malade_id=int(categorie))
    cat_exam = (params.get('categorie_examen') or '').strip()
    if cat_exam.isdigit():
        qs = qs.filter(examen__categorie_id=int(cat_exam))
    else:
        from .models import CategorieExamen
        if CategorieExamen.objects.exists():
            qs = qs.filter(Q(examen__categorie__isnull=True)
                           | Q(examen__categorie__inclure_rapports=True))
    return qs


def _realisees(base):
    qs = (base.filter(statut='REALISE', resultatpatient__isnull=False)
          .exclude(motif_non_realise='EXAMEN_ANNULE')
          .annotate(_date_effective=Coalesce('date_validation', 'created_at')))
    return _annotate_prix(qs)


def _periode_qs(qs, mois):
    return qs.filter(_date_effective__date__gte=mois['debut'],
                     _date_effective__date__lt=mois['fin'])


def _totaux(qs, taux_info=None):
    agg = qs.aggregate(usd=Sum('_prix_usd'), cdf=Sum('_prix_cdf'))
    usd = round(float(agg['usd'] or 0), 2)
    cdf = montant_cdf(usd, agg['cdf'], taux_info)
    return {
        'volume': qs.count(),
        'usd': usd,
        'cdf': round(float(cdf), 2) if cdf is not None else 0.0,
        'cdf_disponible': cdf is not None,
    }


def _par(qs, champ, libelle_champ='—', taux_info=None):
    lignes = (qs.values(champ)
              .annotate(n=Count('id', distinct=True),
                        usd=Sum('_prix_usd'), cdf=Sum('_prix_cdf'))
              .order_by('-n', champ))
    result = []
    total_n = sum(l['n'] or 0 for l in lignes)
    total_usd = sum(float(l['usd'] or 0) for l in lignes)
    for l in lignes:
        valeur = l.get(champ)
        if valeur is None and champ.endswith('__designation'):
            valeur = 'Non renseignée'
        cdf_val = montant_cdf(l['usd'], l['cdf'], taux_info)
        result.append({
            'label': str(valeur or 'Non renseigné'),
            'n': l['n'] or 0,
            'usd': round(float(l['usd'] or 0), 2),
            'cdf': round(float(cdf_val), 2) if cdf_val is not None else 0.0,
            'cdf_disponible': cdf_val is not None,
            'part': round((l['n'] or 0) * 100.0 / total_n, 1) if total_n else 0,
            'part_usd': round(float(l['usd'] or 0) * 100.0 / total_usd, 1)
            if total_usd else 0,
        })
    return result


def _par_prescripteur(qs, taux_info=None):
    lignes = (qs.values('user__first_name', 'user__last_name', 'user__username')
              .annotate(n=Count('id', distinct=True), usd=Sum('_prix_usd'),
                        cdf=Sum('_prix_cdf')).order_by('-n'))
    total_n = sum(l['n'] or 0 for l in lignes)
    total_usd = sum(float(l['usd'] or 0) for l in lignes)
    out = []
    for l in lignes:
        nom = ((l['user__first_name'] or '') + ' ' +
               (l['user__last_name'] or '')).strip() or l['user__username'] or 'Non renseigné'
        cv = montant_cdf(l['usd'], l['cdf'], taux_info)
        out.append({'label': nom, 'n': l['n'] or 0,
                    'usd': round(float(l['usd'] or 0), 2),
                    'cdf': round(float(cv), 2) if cv is not None else 0.0,
                    'cdf_disponible': cv is not None,
                    'part': round((l['n'] or 0) * 100.0 / total_n, 1) if total_n else 0,
                    'part_usd': round(float(l['usd'] or 0) * 100.0 / total_usd, 1) if total_usd else 0})
    return out


def _statut_financier(qs, taux_info=None):
    ids = list(qs.values_list('id', flat=True))
    payes = set(Caisse.objects.filter(
        type_operation='ENTREE', reference__examen_id__in=ids)
        .values_list('reference__examen_id', flat=True).distinct())
    cles = ('Payé cash', 'Convention tierce payeur',
            'En attente – convention tierce payeur')
    result = {k: {'n': 0, 'usd': 0.0, 'cdf': 0.0} for k in cles}
    result['Non renseigné'] = {'n': 0, 'usd': 0.0, 'cdf': 0.0}
    for e in qs.values('id', '_prix_usd', '_prix_cdf',
                       'mode_prise_en_charge',
                       'patient__categorie_malade__designation',
                       'patient__categorie_malade__statut'):
        mode = e.get('mode_prise_en_charge') or 'NON_RENSEIGNE'
        if mode == 'CASH':
            cle = 'Payé cash'
        elif mode == 'CONVENTION':
            cle = 'Convention tierce payeur'
        elif mode == 'ATTENTE_CONVENTION':
            cle = 'En attente – convention tierce payeur'
        elif e['id'] in payes:
            cle = 'Payé cash'
        else:
            cat = ((e['patient__categorie_malade__designation'] or '') + ' ' +
                   (e['patient__categorie_malade__statut'] or '')).lower()
            if any(x in cat for x in ('entreprise', 'convention', 'assurance',
                                      'mutuelle', 'tiers')):
                cle = 'En attente – convention tierce payeur'
            else:
                cle = 'Non renseigné'
        result[cle]['n'] += 1
        result[cle]['usd'] += float(e['_prix_usd'] or 0)
        result[cle]['cdf'] += float(e['_prix_cdf'] or 0)
    out = []
    for k in cles + (('Non renseigné',) if result['Non renseigné']['n'] else ()):
        v = result[k]
        cv = montant_cdf(v['usd'], v['cdf'], taux_info)
        out.append({'label': k, 'n': v['n'], 'usd': round(v['usd'], 2),
                    'cdf': round(cv, 2) if cv is not None else 0.0,
                    'cdf_disponible': cv is not None})
    return out


def _variation(courant, precedent):
    if abs(precedent) < 0.001:
        return 100.0 if abs(courant) > 0.001 else 0.0
    return round((courant - precedent) * 100.0 / precedent, 1)



TRANCHES_AGE = ('0-20 ans', '21-40 ans', '41-60 ans', '61-80 ans', '81 ans et plus')


def _age_tranche(date_nais):
    from datetime import datetime as _dt
    if not date_nais:
        return 'Non renseignée'
    texte = str(date_nais).strip().replace('/', '-')
    naissance = None
    for fmt in ('%Y-%m-%d', '%d-%m-%Y', '%Y'):
        try:
            naissance = _dt.strptime(texte, fmt).date()
            break
        except ValueError:
            continue
    if naissance is None:
        return 'Non renseignée'
    today = timezone.localdate()
    age = today.year - naissance.year - ((today.month, today.day) < (naissance.month, naissance.day))
    if age < 0 or age > 130:
        return 'Non renseignée'
    if age <= 20:
        return TRANCHES_AGE[0]
    if age <= 40:
        return TRANCHES_AGE[1]
    if age <= 60:
        return TRANCHES_AGE[2]
    if age <= 80:
        return TRANCHES_AGE[3]
    return TRANCHES_AGE[4]


def _peut_voir_nominatif(user):
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return True
    try:
        from .models import est_medecin_superviseur
        return bool(est_medecin_superviseur(user))
    except Exception:
        return False


def _frequentation_tables(q, user):
    nominatif = _peut_voir_nominatif(user)
    tables = []
    examens = list(q.select_related('patient', 'examen').order_by('_date_effective', 'id'))
    if nominatif:
        rows = []
        for e in examens:
            p = e.patient
            rows.append([e.id, p.nom if p else '—',
                         getattr(p, 'sexe', '') or '—',
                         _age_tranche(getattr(p, 'date_nais', '')),
                         e._date_effective.strftime('%d/%m/%Y') if e._date_effective else '—',
                         e.examen.examen if e.examen else '—'])
        tables.append({'titre': 'Liste nominative des patients',
                       'columns': ['N° examen', 'Patient', 'Sexe', 'Tranche d’âge',
                                   'Date', 'Examen'],
                       'rows': rows, 'datatable': True})
    # Un patient = une seule tranche d'âge, même s'il a plusieurs examens.
    patients = {}
    sexe_map = {'F': 'Féminin', 'M': 'Masculin'}
    for e in examens:
        p = e.patient
        if p is None:
            continue
        if p.id not in patients:
            sexe = sexe_map.get((getattr(p, 'sexe', '') or '').upper(),
                                getattr(p, 'sexe', '') or 'Non renseigné')
            patients[p.id] = (sexe, _age_tranche(getattr(p, 'date_nais', '')))
    total_patients = len(patients)
    sexe_age = {}
    for sexe, tranche in patients.values():
        sexe_age[(sexe, tranche)] = sexe_age.get((sexe, tranche), 0) + 1
    sexes = [s for s in ('Féminin', 'Masculin', 'Non renseigné')
             if any(k[0] == s for k in sexe_age)]
    for s in sorted({k[0] for k in sexe_age} - set(sexes)):
        sexes.append(s)
    rows = []
    for sexe in sexes:
        for tranche in list(TRANCHES_AGE) + ['Non renseignée']:
            if tranche == 'Non renseignée' and not any(
                    k == (sexe, tranche) for k in sexe_age):
                continue
            n = sexe_age.get((sexe, tranche), 0)
            rows.append([sexe, tranche, n,
                         '%s %%' % (round(n * 100.0 / total_patients, 1)
                                    if total_patients else 0)])
    rows.append(['TOTAL', 'Toutes tranches', total_patients,
                 '100.0 %' if total_patients else '0.0 %'])
    tables.append({'titre': 'Fréquentation par sexe et tranche d’âge',
                   'columns': ['Sexe', 'Tranche d’âge', 'Effectif', 'Part %'],
                   'rows': rows})
    jours = {}
    for e in examens:
        jour = e._date_effective.strftime('%d/%m/%Y') if e._date_effective else '—'
        jours.setdefault(jour, set()).add(e.patient_id)
    tables.append({'titre': 'Fréquentation par jour',
                   'columns': ['Date', 'Patients distincts'],
                   'rows': [[j, len(ids)] for j, ids in sorted(jours.items())],
                   'datatable': True})
    return tables


def _detail_table(q, user, famille, taux_info=None):
    nominatif = _peut_voir_nominatif(user)
    rows = []
    if famille == 'IMAGERIE':
        qs = q.select_related('patient', 'examen', 'examen__type', 'specialiste')
        columns = ['N° examen', 'Patient', 'Examen', 'Type', 'Date',
                   'Médecin protocolant', 'Montant USD', 'Montant CDF', 'Statut']
    else:
        qs = (q.select_related('patient', 'examen', 'examen__type', 'valide_par')
              .prefetch_related('resultatpatient_set__user'))
        columns = ['N° examen', 'Patient', 'Examen', 'Type', 'Date',
                   'Technicien', 'Montant USD', 'Montant CDF', 'Statut']
    for e in qs.order_by('_date_effective', 'id'):
        p = e.patient
        if famille == 'IMAGERIE':
            specialiste = getattr(e, 'specialiste', None)
            intervenant = ((getattr(specialiste, 'Nom', '') or '').strip()
                           or '—') if specialiste else '—'
        else:
            resultats = list(e.resultatpatient_set.all())
            u = resultats[0].user if resultats else None
            if u is not None:
                intervenant = ((u.get_full_name() or '').strip()
                               or getattr(u, 'username', '') or '—')
            elif getattr(e, 'valide_par_id', None):
                vp = e.valide_par
                intervenant = ((vp.get_full_name() or '').strip()
                               or getattr(vp, 'username', '') or '—')
            else:
                intervenant = '—'
        rows.append([e.id, (p.nom if p and nominatif else '—'),
                     e.examen.examen if e.examen else '—',
                     getattr(e.examen.type, 'designation', '—') if e.examen and e.examen.type else '—',
                     e._date_effective.strftime('%d/%m/%Y') if e._date_effective else '—',
                     intervenant,
                     '%.2f' % float(e._prix_usd or 0),
                     _cdf_str(float(e._prix_usd or 0), e._prix_cdf, taux_info),
                     e.get_statut_display() if hasattr(e, 'get_statut_display') else (e.statut or '—')])
    return {'titre': 'Détail des examens réalisés',
            'columns': columns,
            'rows': rows, 'datatable': True}




def _detail_par_categorie(q, famille, taux_info=None):
    """Détail des examens réalisés regroupés par TYPE d'examen et exécutant."""
    if famille == 'IMAGERIE':
        qs = q.select_related('examen', 'examen__type', 'specialiste').order_by(
            '_date_effective', 'id')
    else:
        qs = (q.select_related('examen', 'examen__type')
              .prefetch_related('resultatpatient_set__user')
              .order_by('_date_effective', 'id'))
    lignes = {}
    for e in qs:
        examen = e.examen
        type_examen = 'Non renseigné'
        if examen is not None:
            if getattr(examen, 'type_id', None) and getattr(examen, 'type', None):
                type_examen = examen.type.designation or 'Non renseigné'
            elif getattr(examen, 'famille', None):
                type_examen = examen.famille
        date = e._date_effective.strftime('%d/%m/%Y') if e._date_effective else '—'
        if famille == 'IMAGERIE':
            medecin = getattr(e, 'specialiste', None)
            professionnel = ((getattr(medecin, 'Nom', '') or '').strip()
                             if medecin else '') or 'Non renseigné'
            specialite = ((getattr(medecin, 'grade', '') or '').strip()
                          if medecin else '') or '—'
            cle = (type_examen, professionnel, specialite)
        else:
            resultats = list(e.resultatpatient_set.all())
            executant = resultats[0].user if resultats else None
            professionnel = ''
            if executant is not None:
                professionnel = ((executant.get_full_name() or '').strip()
                                 or getattr(executant, 'username', '') or '')
            professionnel = professionnel or 'Non renseigné'
            specialite = '—'
            cle = (type_examen, professionnel)
        usd = float(e._prix_usd or 0)
        cdf_val = montant_cdf(usd, e._prix_cdf, taux_info)
        agg = lignes.setdefault(cle, {'n': 0, 'usd': 0.0, 'cdf': 0.0,
                                      'cdf_disponible': cdf_val is not None})
        agg['n'] += 1
        agg['usd'] += usd
        if cdf_val is not None:
            agg['cdf'] += float(cdf_val)
        else:
            agg['cdf_disponible'] = False

    rows = []
    par_prof = {}
    par_type = {}
    total_n = 0
    total_usd = 0.0
    total_cdf = 0.0
    cdf_ok = True
    for i, (cle, v) in enumerate(sorted(lignes.items()), 1):
        type_examen, professionnel = cle[0], cle[1]
        specialite = cle[2] if len(cle) > 2 else '—'
        if famille == 'IMAGERIE':
            rows.append([i, type_examen, professionnel, specialite, v['n'],
                         '%.2f' % v['usd'],
                         '%.2f' % v['cdf'] if v['cdf_disponible'] else 'CDF indisponible'])
        else:
            rows.append([i, type_examen, professionnel, v['n'],
                         '%.2f' % v['usd'],
                         '%.2f' % v['cdf'] if v['cdf_disponible'] else 'CDF indisponible'])
        prof = par_prof.setdefault(professionnel, {'n': 0, 'usd': 0.0, 'cdf': 0.0})
        prof['n'] += v['n']; prof['usd'] += v['usd']; prof['cdf'] += v['cdf']
        typ = par_type.setdefault(type_examen, {'n': 0, 'usd': 0.0, 'cdf': 0.0})
        typ['n'] += v['n']; typ['usd'] += v['usd']; typ['cdf'] += v['cdf']
        total_n += v['n']; total_usd += v['usd']; total_cdf += v['cdf']
        cdf_ok = cdf_ok and v['cdf_disponible']

    if famille == 'IMAGERIE':
        columns = ['N°', 'Type d’examen', 'Médecin ayant protocolé',
                   'Spécialité', 'Nombre d’examens', 'Montant total USD',
                   'Montant total CDF']
        prof_label = 'Médecin'
    else:
        columns = ['N°', 'Type d’examen',
                   'Technicien ayant réalisé', 'Nombre d’examens',
                   'Montant total USD', 'Montant total CDF']
        prof_label = 'Technicien'
    tables = [{'titre': 'Détail des examens réalisés par type',
               'columns': columns, 'rows': rows, 'datatable': True}]
    tables.append({
        'titre': 'Totaux par %s' % ('médecin' if famille == 'IMAGERIE' else 'technicien'),
        'columns': [prof_label, 'Nombre d’examens', 'Montant total USD', 'Montant total CDF'],
        'rows': [[k, v['n'], '%.2f' % v['usd'],
                  '%.2f' % v['cdf'] if cdf_ok else 'CDF indisponible']
                 for k, v in sorted(par_prof.items())],
        'datatable': True,
    })
    tables.append({
        'titre': 'Totaux par type d’examen',
        'columns': ['Type d’examen', 'Nombre d’examens', 'Montant total USD', 'Montant total CDF'],
        'rows': [[k, v['n'], '%.2f' % v['usd'],
                  '%.2f' % v['cdf'] if cdf_ok else 'CDF indisponible']
                 for k, v in sorted(par_type.items())],
        'datatable': True,
    })
    tables.append({
        'titre': 'Total général',
        'columns': ['Total général', 'Nombre d’examens', 'Montant total USD', 'Montant total CDF'],
        'rows': [['Total général', total_n, '%.2f' % total_usd,
                  '%.2f' % total_cdf if cdf_ok else 'CDF indisponible']],
    })
    return tables


def _non_realises_table(base, mois):
    qs = (base.filter(created_at__date__gte=mois['debut'],
                      created_at__date__lt=mois['fin'])
          .filter(Q(statut='ANNULE') | Q(motif_non_realise__isnull=False))
          .exclude(motif_non_realise='').distinct())
    rows = []
    for e in qs.select_related('patient', 'examen')[:500]:
        rows.append([e.id, e.patient.nom if e.patient else '—',
                     e.examen.examen if e.examen else '—',
                     e.created_at.strftime('%d/%m/%Y') if e.created_at else '—',
                     getattr(e, 'motif_non_realise', '') or '—',
                     e.statut or '—'])
    return {'titre': 'Examens non réalisés ou annulés',
            'columns': ['N° examen', 'Patient', 'Examen', 'Date', 'Motif', 'Statut'],
            'rows': rows, 'datatable': True}


def _activite_et_finances(q, famille, totaux, taux_info=None):
    tables = []
    volume = totaux['volume']
    if famille == 'IMAGERIE':
        rows = []
        for l in (q.exclude(specialiste__isnull=True)
                  .values('specialiste__Nom', 'specialiste__grade')
                  .annotate(n=Count('id', distinct=True)).order_by('-n')):
            rows.append([l['specialiste__Nom'] or '—',
                         l['specialiste__grade'] or '—', l['n'],
                         '%s %%' % (round(l['n'] * 100.0 / volume, 1) if volume else 0)])
        tables.append({'titre': 'Activité par médecin (examens protocolés)',
                       'columns': ['Médecin', 'Spécialité', 'Examens protocolés', 'Part %'],
                       'rows': rows, 'datatable': True})
    else:
        technicians = {}
        for e in q.values('resultatpatient__user__first_name',
                          'resultatpatient__user__last_name',
                          'resultatpatient__user__username',
                          'valide_par__first_name', 'valide_par__last_name',
                          'valide_par__username'):
            rn = ((e['resultatpatient__user__first_name'] or '') + ' ' +
                  (e['resultatpatient__user__last_name'] or '')).strip() or e['resultatpatient__user__username'] or 'Non attribué'
            vn = ((e['valide_par__first_name'] or '') + ' ' +
                  (e['valide_par__last_name'] or '')).strip() or e['valide_par__username'] or 'Non attribué'
            technicians.setdefault(rn, {'realises': 0, 'valides': 0})['realises'] += 1
            if vn != 'Non attribué':
                technicians.setdefault(vn, {'realises': 0, 'valides': 0})['valides'] += 1
        rows = []
        for nom, v in sorted(technicians.items(), key=lambda x: -(x[1]['realises'] + x[1]['valides'])):
            total = v['realises'] + v['valides']
            rows.append([nom, v['realises'], v['valides'], total,
                         '%s %%' % (round(total * 100.0 / volume, 1) if volume else 0)])
        tables.append({'titre': 'Activité par technicien (analyses réalisées et validées)',
                       'columns': ['Technicien', 'Analyses réalisées', 'Analyses validées',
                                   'Total', 'Part %'], 'rows': rows})
    # Finances
    ids = list(q.values_list('id', flat=True))
    enc = Caisse.objects.filter(type_operation='ENTREE',
                                reference__examen_id__in=ids).aggregate(
        usd=Sum('montant_dollars'), cdf=Sum('montant_francs'))
    enc_usd = round(float(enc['usd'] or 0), 2)
    enc_cdf = round(float(enc['cdf'] or 0), 2)
    enc_cdf_aff = montant_cdf(enc_usd, enc_cdf, taux_info)
    tables.append({'titre': 'Rapport financier',
                   'columns': ['Indicateur', 'Montant USD', 'Montant CDF'],
                   'rows': [
                       ['Montant facturé / réalisé', '%.2f' % totaux['usd'], _cdf_str(totaux['usd'], None, taux_info)],
                       ['Encaissé', '%.2f' % enc_usd, ('%.2f' % enc_cdf_aff) if enc_cdf_aff is not None else 'CDF indisponible'],
                       ['Reste à encaisser', '%.2f' % max(0, totaux['usd'] - enc_usd),
                        _cdf_str(max(0, totaux['usd'] - enc_usd), None, taux_info)],
                   ]})
    # Délais (uniquement à partir des dates réellement enregistrées)
    delais = []
    for e in q:
        if e.date_validation and e.created_at:
            heures = (e.date_validation - e.created_at).total_seconds() / 3600.0
            if heures >= 0:
                delais.append(heures)
    moyenne = round(sum(delais) / len(delais), 2) if delais else None
    tables.append({'titre': 'Délais de réalisation',
                   'columns': ['Indicateur', 'Valeur'],
                   'rows': [['Examens avec dates exploitables', len(delais)],
                            ['Délai moyen (heures)', moyenne if moyenne is not None else 'Non disponible']]})
    return tables


def construire_section(user, famille, code, mois=None, params=None):
    """Construit les données agrégées d'une section ou du rapport complet."""
    month_list = mois_calendaires(mois)
    courant = month_list[0]
    taux_info = taux_change_contexte(user=user)
    base = _filtre_base(user, famille, params)
    realisees = _realisees(base)
    qs_mois = [_periode_qs(realisees, m) for m in month_list]
    totaux_mois = [_totaux(q, taux_info) for q in qs_mois]
    service_label = 'Imagerie médicale' if famille == 'IMAGERIE' else 'Laboratoire'

    sections = {}
    # 1. Résumé exécutif
    q = qs_mois[0]
    mod = _par(q, 'examen__type__designation', taux_info=taux_info)
    cats = _par(q, 'patient__categorie_malade__designation', taux_info=taux_info)
    pres = _par_prescripteur(q, taux_info)
    sections['resume'] = {
        'titre': 'Résumé exécutif',
        'cards': [
            ('Examens réalisés', totaux_mois[0]['volume']),
            ('Chiffre d’affaires USD', '%.2f' % totaux_mois[0]['usd']),
            ('Chiffre d’affaires CDF', ('%.2f' % totaux_mois[0]['cdf'] if totaux_mois[0].get('cdf_disponible', True) else 'CDF indisponible')),
            ('Modalité prédominante', mod[0]['label'] if mod else '—'),
            ('Catégorie principale', cats[0]['label'] if cats else '—'),
            ('Principal prescripteur', pres[0]['label'] if pres else '—'),
            ('Taux de change CDF', ('%.2f (%s)' % (taux_info['taux'], taux_info['source'])) if taux_info.get('disponible') else taux_info.get('message', 'CDF indisponible')),
        ],
        'tables': [],
    }
    sections['resume']['tables'] = _frequentation_tables(q, user)
    # 2. Modalités
    table_mod = [[l['label'], l['n'], '%.2f' % l['usd'],
                  ('%.2f' % l['cdf'] if l.get('cdf_disponible', True) else 'CDF indisponible'), '%s %%' % l['part']] for l in mod]
    sections['modalites'] = {
        'titre': 'Analyse de l’activité par modalité',
        'cards': [('Volume total', totaux_mois[0]['volume']),
                  ('CA USD', '%.2f' % totaux_mois[0]['usd']),
                  ('CA CDF', ('%.2f' % totaux_mois[0]['cdf'] if totaux_mois[0].get('cdf_disponible', True) else 'CDF indisponible'))],
        'tables': [
            {'titre': 'Activité par modalité',
             'columns': ['Modalité / type', 'Examens', 'CA USD', 'CA CDF', 'Part %'],
             'rows': table_mod, 'datatable': True},
            {'titre': 'Répartition par statut financier',
             'columns': ['Statut financier', 'Examens', 'Montant USD', 'Montant CDF'],
             'rows': [[r['label'], r['n'], '%.2f' % r['usd'],
                       '%.2f' % r['cdf']] for r in _statut_financier(q, taux_info)]},
            _detail_table(q, user, famille, taux_info),
            _non_realises_table(base, month_list[0]),
        ],
    }
    sections['modalites']['tables'] += _detail_par_categorie(q, famille, taux_info)
    # 3. Partenaires = catégories de patients existantes
    sections['partenaires'] = {
        'titre': 'Performance mensuelle par partenaire',
        'cards': [('Catégories', len(cats)),
                  ('Volume total', totaux_mois[0]['volume']),
                  ('CA USD', '%.2f' % totaux_mois[0]['usd'])],
        'tables': [{'titre': 'Par catégorie de patient',
                    'columns': ['Catégorie / partenaire', 'Examens',
                                'CA USD', 'CA CDF', 'Part %'],
                    'rows': [[l['label'], l['n'], '%.2f' % l['usd'],
                              ('%.2f' % l['cdf'] if l.get('cdf_disponible', True) else 'CDF indisponible'), '%s %%' % l['part']]
                             for l in cats], 'datatable': True}],
    }
    # 4. Prescripteurs
    sections['prescripteurs'] = {
        'titre': 'Performance mensuelle par médecin prescripteur',
        'cards': [('Prescripteurs', len(pres)),
                  ('Examens prescrits', totaux_mois[0]['volume']),
                  ('CA USD', '%.2f' % totaux_mois[0]['usd'])],
        'tables': [{'titre': 'Par médecin prescripteur',
                    'columns': ['Médecin prescripteur', 'Examens prescrits',
                                'CA USD', 'CA CDF', 'Part %'],
                    'rows': [[l['label'], l['n'], '%.2f' % l['usd'],
                              ('%.2f' % l['cdf'] if l.get('cdf_disponible', True) else 'CDF indisponible'), '%s %%' % l['part']]
                             for l in pres], 'datatable': True}],
        'note': 'Les rétrocessions ne sont affichées que si elles sont réellement disponibles dans les données.',
    }
    # 5. Productivité médicale
    if famille == 'IMAGERIE':
        prod_raw = (q.exclude(specialiste__isnull=True)
                    .values('specialiste__Nom')
                    .annotate(n=Count('id', distinct=True))
                    .order_by('-n'))
        prod = [{'label': l['specialiste__Nom'] or '—',
                 'n': l['n'],
                 'part': round(l['n'] * 100.0 / totaux_mois[0]['volume'], 1)
                 if totaux_mois[0]['volume'] else 0}
                for l in prod_raw]
        prod_label = 'Protocoles / examens traités'
    else:
        prod_raw = (q.values('valide_par__first_name', 'valide_par__last_name',
                             'valide_par__username')
                    .annotate(n=Count('id', distinct=True)).order_by('-n'))
        total_vol = totaux_mois[0]['volume']
        prod = []
        for l in prod_raw:
            nom = ((l['valide_par__first_name'] or '') + ' ' +
                   (l['valide_par__last_name'] or '')).strip()
            prod.append({'label': nom or l['valide_par__username'] or 'Non attribué',
                         'n': l['n'],
                         'part': round(l['n'] * 100.0 / total_vol, 1)
                         if total_vol else 0})
        prod_label = 'Analyses / résultats traités'
    sections['productivite'] = {
        'titre': 'Productivité médicale',
        'cards': [('Professionnels', len(prod)),
                  ('Volume total', totaux_mois[0]['volume'])],
        'tables': [{'titre': 'Par professionnel',
                    'columns': ['Professionnel', prod_label, 'Part %'],
                    'rows': [[l['label'], l['n'], '%s %%' % l['part']]
                             for l in prod], 'datatable': True}] + _activite_et_finances(q, famille, totaux_mois[0], taux_info),
    }
    # 6. Comparatif 3 mois
    lignes_comp = []
    for i, (m, t) in enumerate(zip(month_list, totaux_mois)):
        mq = qs_mois[i]
        top_mod = _par(mq, 'examen__type__designation')[:1]
        top_cat = _par(mq, 'patient__categorie_malade__designation')[:1]
        top_pres = _par_prescripteur(mq)[:1]
        precedent = totaux_mois[i + 1] if i + 1 < len(totaux_mois) else None
        lignes_comp.append({
            'label': m['label'],
            'volume': t['volume'],
            'usd': t['usd'], 'cdf': t['cdf'],
            'modalite': top_mod[0]['label'] if top_mod else '—',
            'categorie': top_cat[0]['label'] if top_cat else '—',
            'prescripteur': top_pres[0]['label'] if top_pres else '—',
            'var_volume': _variation(t['volume'], precedent['volume'])
            if precedent else None,
            'var_usd': _variation(t['usd'], precedent['usd'])
            if precedent else None,
        })
    sections['comparatif'] = {
        'titre': 'Tableau comparatif des performances sur trois mois',
        'cards': [('Mois comparés', len(month_list)),
                  ('Volume mois courant', totaux_mois[0]['volume']),
                  ('CA USD mois courant', '%.2f' % totaux_mois[0]['usd'])],
        'tables': [{'titre': 'Comparaison des trois derniers mois',
                    'columns': ['Mois', 'Examens', 'CA USD', 'CA CDF',
                                'Modalité principale', 'Catégorie principale',
                                'Prescripteur principal', 'Var. volume %',
                                'Var. CA USD %'],
                    'rows': [[l['label'], l['volume'], '%.2f' % l['usd'],
                              ('%.2f' % l['cdf'] if l.get('cdf_disponible', True) else 'CDF indisponible'), l['modalite'], l['categorie'],
                              l['prescripteur'],
                              ('%s %%' % l['var_volume']
                               if l['var_volume'] is not None else '—'),
                              ('%s %%' % l['var_usd']
                               if l['var_usd'] is not None else '—')]
                             for l in lignes_comp], 'datatable': True}],
    }
    # Code de section
    if code in ('mensuel_complet', 'complet', 'all'):
        selected = [dict(sections[k], code=k) for k, _ in SECTIONS]
    elif code.startswith('mensuel_'):
        cle = code.replace('mensuel_', '')
        selected = [dict(sections[cle], code=cle)] if cle in sections else []
    elif code in sections:
        selected = [dict(sections[code], code=code)]
    else:
        selected = []
    return {
        'famille': famille,
        'service_label': service_label,
        'code': code,
        'titre': CODES.get(code, code),
        'mois': month_list,
        'courant': courant,
        'totaux': totaux_mois[0],
        'taux_change': taux_info,
        'sections': selected,
    }


def generer_pdf(contexte, request, code='mensuel_complet'):
    """PDF agrégé sans commentaire d'analyse, avec les six rubriques."""
    from io import BytesIO
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer, Table,
                                    TableStyle)
    from django.utils.html import escape
    from .rapport_theme import (dessiner_entete_et_pied, marge_haute,
                                styles_de_base)
    from .report_logo import logo_de

    buffer = BytesIO()
    base = styles_de_base()
    title = ParagraphStyle('MensuelTitre', parent=base['TitreDocument'],
                           fontSize=14, leading=17, alignment=1)
    meta = ParagraphStyle('MensuelMeta', parent=base['Normal'],
                          fontName='Helvetica', fontSize=8, leading=11)
    section_style = ParagraphStyle('MensuelSection', parent=base['SousTitre'],
                                   fontSize=10, leading=13)
    petit = ParagraphStyle('MensuelPetit', parent=base['Normal'],
                           fontName='Helvetica', fontSize=7, leading=9)
    petit_b = ParagraphStyle('MensuelPetitB', parent=petit,
                             fontName='Helvetica-Bold')
    pagesize = A4
    largeur = pagesize[0] - 2.4 * cm
    succ = getattr(request.user, 'surcu', None)
    story = [
        Paragraph('%s — %s' % (contexte['service_label'].upper(),
                               contexte['titre'].upper()), title),
        Spacer(1, 6),
        Paragraph('Période : <b>%s</b>' % escape(
            ' / '.join(m['label'] for m in contexte['mois'])), meta),
        Paragraph('Établissement : <b>%s</b> — Généré le %s par <b>%s</b>' % (
            escape(str(getattr(succ, 'designation', '') or '—')),
            timezone.localtime().strftime('%d/%m/%Y %H:%M'),
            escape(request.user.get_full_name() or request.user.username)), meta),
        Spacer(1, 10),
    ]
    for sec in contexte['sections']:
        story.append(Paragraph(escape(sec['titre'].upper()), section_style))
        story.append(Spacer(1, 4))
        cards = sec.get('cards') or []
        if cards:
            rows = [[Paragraph(escape(str(k)), petit_b),
                     Paragraph(escape(str(v)), petit)] for k, v in cards]
            t = Table(rows, colWidths=[largeur * .36, largeur * .64])
            t.setStyle([('GRID', (0, 0), (-1, -1), .35, colors.HexColor('#9AA5B1')),
                        ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#F2F4FA')),
                        ('FONTSIZE', (0, 0), (-1, -1), 8),
                        ('TOPPADDING', (0, 0), (-1, -1), 3),
                        ('BOTTOMPADDING', (0, 0), (-1, -1), 3)])
            story += [t, Spacer(1, 6)]
        for table in sec.get('tables') or []:
            story.append(Paragraph(escape(table.get('titre', '')), petit_b))
            story.append(Spacer(1, 3))
            cols = table.get('columns') or []
            rows = [[Paragraph(escape(str(c)), petit_b) for c in cols]]
            for row in table.get('rows') or []:
                if isinstance(row, dict):
                    vals = [row.get(c, '—') for c in cols]
                else:
                    vals = list(row)
                rows.append([Paragraph(escape(str(v if v is not None else '—')), petit)
                             for v in vals])
            widths = [largeur / max(1, len(cols))] * max(1, len(cols))
            t = Table(rows, colWidths=widths, repeatRows=1)
            t.setStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#DDE3EA')),
                        ('GRID', (0, 0), (-1, -1), .3, colors.HexColor('#9AA5B1')),
                        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                        ('TOPPADDING', (0, 0), (-1, -1), 2),
                        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
                        ('LEFTPADDING', (0, 0), (-1, -1), 2),
                        ('RIGHTPADDING', (0, 0), (-1, -1), 2)])
            story += [t, Spacer(1, 8)]
        story.append(Spacer(1, 4))
    doc = SimpleDocTemplate(buffer, pagesize=pagesize,
                            leftMargin=1.2 * cm, rightMargin=1.2 * cm,
                            topMargin=marge_haute(), bottomMargin=3.4 * cm,
                            title=contexte['titre'],
                            author=request.user.get_full_name() or request.user.username)
    def entete(canvas, document):
        dessiner_entete_et_pied(canvas, document, succ,
                                logo=logo_de(succ),
                                mention='Rapport mensuel — %s' % contexte['service_label'])
    doc.build(story, onFirstPage=entete, onLaterPages=entete)
    return buffer.getvalue()

def generer_excel(contexte, request, code='mensuel_complet'):
    """Export Excel agrégé reprenant les tableaux du rapport mensuel."""
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = 'Rapport mensuel'
    bold = Font(bold=True)
    fill = PatternFill('solid', fgColor='DDE3EA')
    ligne = 1
    ws.cell(row=ligne, column=1, value='%s — %s' % (
        contexte['service_label'], contexte['titre'])).font = Font(bold=True, size=13)
    ligne += 1
    ws.cell(row=ligne, column=1, value='Période : %s' % ' / '.join(
        m['label'] for m in contexte['mois']))
    ligne += 2
    for sec in contexte['sections']:
        ws.cell(row=ligne, column=1, value=sec['titre']).font = bold
        ligne += 1
        for k, v in sec.get('cards') or []:
            ws.cell(row=ligne, column=1, value=str(k))
            ws.cell(row=ligne, column=2, value=str(v))
            ligne += 1
        for table in sec.get('tables') or []:
            ws.cell(row=ligne, column=1, value=table.get('titre', '')).font = bold
            ligne += 1
            cols = table.get('columns') or []
            for j, c in enumerate(cols, 1):
                cell = ws.cell(row=ligne, column=j, value=str(c))
                cell.font = bold; cell.fill = fill
                cell.alignment = Alignment(wrap_text=True, vertical='top')
            ligne += 1
            for row in table.get('rows') or []:
                for j, val in enumerate(row, 1):
                    ws.cell(row=ligne, column=j, value=val)
                ligne += 1
            ligne += 1
        ligne += 1
    for i in range(1, 10):
        ws.column_dimensions[get_column_letter(i)].width = 22
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
