# -*- coding: utf-8 -*-
"""Service centralisé de conversion USD → CDF pour les rapports ApexMed/Mediflow.

Priorité : taux de la société, puis taux de la succursale, puis taux de la
société principale « Surcircle ». Aucune valeur fixe n'est utilisée.
"""
from parametrage.models import Flocation, Sirccussal
from gestionstock.models import Societe


def _positif(valeur):
    try:
        v = float(valeur or 0)
    except (TypeError, ValueError):
        return 0.0
    return v if v > 0 else 0.0


def _societe_secours():
    return (Societe.objects.filter(libelle__icontains='surcircle').first()
            or Societe.objects.filter(designation__icontains='surcircle').first()
            if hasattr(Societe, 'designation') else
            Societe.objects.filter(libelle__icontains='surcircle').first())


def taux_change_contexte(user=None, societe=None, succursale=None):
    """Retourne le taux applicable et sa source pour tout un rapport."""
    if succursale is None and user is not None:
        succursale = getattr(user, 'surcu', None)
    if societe is None and succursale is not None:
        societe = getattr(succursale, 'societe', None)
    nom_societe = getattr(societe, 'libelle', '') or '—'
    nom_succursale = getattr(succursale, 'designation', '') or getattr(
        succursale, 'lib', '') or '—'

    # 1. Taux de la société concernée.
    if societe is not None:
        taux = _positif(getattr(societe, 'taux_change', None))
        if taux > 0:
            return {'taux': taux, 'source': 'société',
                    'source_detail': nom_societe, 'disponible': True,
                    'societe': nom_societe, 'succursale': nom_succursale,
                    'message': ''}

    # 2. Taux de la succursale concernée (champ dédié ou poste/emplacement).
    if succursale is not None:
        taux = _positif(getattr(succursale, 'taux_change', None))
        if taux > 0:
            return {'taux': taux, 'source': 'succursale',
                    'source_detail': nom_succursale, 'disponible': True,
                    'societe': nom_societe, 'succursale': nom_succursale,
                    'message': ''}
        codes = [c for c in (getattr(succursale, 'lib', None),
                             getattr(succursale, 'designation', None),
                             getattr(succursale, 'id', None)) if c]
        for code in codes:
            lieu = Flocation.objects.filter(location=str(code)).first()
            if lieu is not None:
                taux = _positif(lieu.txchange)
                if taux > 0:
                    return {'taux': taux, 'source': 'succursale',
                            'source_detail': nom_succursale, 'disponible': True,
                            'societe': nom_societe, 'succursale': nom_succursale,
                            'message': ''}

    # 3. Taux de secours configuré sur la société principale Surcircle.
    secours = None
    try:
        secours = Societe.objects.filter(libelle__icontains='surcircle').first()
    except Exception:
        secours = None
    if secours is not None:
        taux = _positif(getattr(secours, 'taux_change', None))
        if taux > 0:
            return {'taux': taux, 'source': 'Surcircle (secours)',
                    'source_detail': getattr(secours, 'libelle', 'Surcircle'),
                    'disponible': True, 'societe': nom_societe,
                    'succursale': nom_succursale, 'message': ''}

    return {'taux': 0.0, 'source': 'indisponible', 'source_detail': '',
            'disponible': False, 'societe': nom_societe,
            'succursale': nom_succursale,
            'message': 'Conversion CDF indisponible faute de taux valide pour la société %s / succursale %s.' % (nom_societe, nom_succursale)}


def convertir_usd_cdf(montant_usd, taux_info):
    if not taux_info or not taux_info.get('disponible') or not taux_info.get('taux'):
        return None
    try:
        return round(float(montant_usd or 0) * float(taux_info['taux']), 2)
    except (TypeError, ValueError):
        return None


def montant_cdf(usd, cdf_stocke, taux_info):
    """CDF stocké s'il est réellement positif, sinon conversion automatique."""
    try:
        c = float(cdf_stocke or 0)
    except (TypeError, ValueError):
        c = 0.0
    if c > 0:
        return round(c, 2)
    if taux_info and taux_info.get('disponible') and float(usd or 0) > 0:
        return convertir_usd_cdf(usd, taux_info)
    return None
