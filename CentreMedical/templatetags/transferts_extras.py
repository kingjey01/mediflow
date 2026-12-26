"""Filtres d'affichage des rapports de transferts (tâche 158)."""
from django import template

register = template.Library()


@register.filter
def nombre(valeur):
    """Un nombre sans décimales inutiles, au format du PDF (`%g`)."""
    try:
        return '%g' % float(valeur or 0)
    except (TypeError, ValueError):
        return valeur


@register.filter
def montant(valeur, devise):
    """Un montant avec séparateur de milliers et sa devise.

    MÊME FORMAT QUE LE PDF (`_montant`), pour que l'aperçu et l'imprimé
    affichent exactement la même chaîne, quelle que soit la locale Django.
    """
    try:
        return '%s %s' % (
            f'{float(valeur or 0):,.2f}'.replace(',', ' '),
            (devise or '').strip())
    except (TypeError, ValueError):
        return '—'
