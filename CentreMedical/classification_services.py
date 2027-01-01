# -*- coding: utf-8 -*-
"""Classification centralisée des services de soins (référence ApexMed).

Codes de référence ApexMed :
  * APTITUDE_PHYSIQUE      → parcours aptitude / médecine du travail
  * CONSULTATION_TRAVAIL   → parcours consultation médecine du travail

Les services historiques ou personnalisés (ex. APTITUDE_MT_TEST, Petite
physique) sont rapprochés par code puis, à défaut seulement, par désignation.
La classification ne remplace jamais un code en base.
"""
import unicodedata

CODE_SERVICE_APTITUDE = 'APTITUDE_PHYSIQUE'
CODE_SERVICE_CONSULTATION_TRAVAIL = 'CONSULTATION_TRAVAIL'


def _sans_accents(texte):
    return (unicodedata.normalize('NFKD', str(texte or ''))
            .encode('ascii', 'ignore').decode('ascii'))


def normaliser_code(code):
    brut = _sans_accents(code).strip().upper().replace('-', '_').replace(' ', '_')
    return '_'.join(p for p in brut.split('_') if p)


def normaliser_designation(designation):
    return ' '.join(_sans_accents(designation).upper().split())


def classer_service_code(code, designation=''):
    """Retourne 'APTITUDE', 'TRAVAIL' ou ''."""
    c = normaliser_code(code)
    d = normaliser_designation(designation)
    if c in (CODE_SERVICE_APTITUDE, 'PETITE_PHYSIQUE', 'APTITUDE_PETITE_PHYSIQUE'):
        return 'APTITUDE'
    if c.startswith('APTITUDE') or 'PETITE_PHYSIQUE' in c:
        return 'APTITUDE'
    if c in (CODE_SERVICE_CONSULTATION_TRAVAIL, 'CONSULT_TRAVAIL') or 'TRAVAIL' in c:
        return 'TRAVAIL'
    # Repli sur la désignation uniquement quand le code n'est pas reconnu.
    if 'APTITUDE' in d or 'PETITE PHYSIQUE' in d:
        return 'APTITUDE'
    if ('MEDECINE DU TRAVAIL' in d or 'CONSULTATION TRAVAIL' in d
            or 'CONSULTATION DE MEDECINE DU TRAVAIL' in d):
        return 'TRAVAIL'
    return ''


def classer_service(service):
    if service is None:
        return ''
    return classer_service_code(getattr(service, 'code', ''),
                                getattr(service, 'designation', ''))


def ids_services_parcours(parcours=''):
    """IDs des services du référentiel appartenant au parcours demandé.

    parcours : 'aptitude', 'travail' ou '' (les deux).
    """
    from .models import ServiceSoin
    ids = []
    for sid, code, designation in ServiceSoin.objects.values_list(
            'id', 'code', 'designation'):
        classe = classer_service_code(code, designation)
        if not classe:
            continue
        if parcours == 'aptitude' and classe != 'APTITUDE':
            continue
        if parcours == 'travail' and classe != 'TRAVAIL':
            continue
        ids.append(sid)
    return ids


def q_services_parcours(prefixe, parcours=''):
    """Q pour filtrer un modèle portant la FK `prefixe` vers ServiceSoin."""
    from django.db.models import Q
    ids = ids_services_parcours(parcours)
    if not ids:
        return Q(pk__in=[])
    return Q(**{('%s_id__in' % prefixe): ids})


def parcours_consultation(consultation):
    """'TRAVAIL', 'APTITUDE' ou '' pour une consultation (épisode ou venue)."""
    if consultation is None:
        return ''
    classes = set()
    if consultation.service_soin_id and consultation.service_soin:
        classes.add(classer_service(consultation.service_soin))
    for passage in consultation.passages.all():
        if passage.service_soin_id and passage.service_soin:
            classes.add(classer_service(passage.service_soin))
    if 'TRAVAIL' in classes:
        return 'TRAVAIL'
    if 'APTITUDE' in classes:
        return 'APTITUDE'
    return ''


def est_medecine_travail(consultation):
    return bool(parcours_consultation(consultation))


def est_aptitude(consultation):
    if consultation is None:
        return False
    if consultation.service_soin_id and est_parcours_aptitude_service(consultation.service_soin):
        return True
    return any(est_parcours_aptitude_service(p.service_soin)
               for p in consultation.passages.all() if p.service_soin_id)


def est_parcours_aptitude_service(service):
    return classer_service(service) == 'APTITUDE'
