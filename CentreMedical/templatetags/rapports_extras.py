# -*- coding: utf-8 -*-
"""Petits filtres pour les tableaux de rapports génériques."""
from django import template

register = template.Library()


@register.filter
def get_item(dictionnaire, cle):
    """Valeur d'un dictionnaire pour une clé calculée dans le gabarit."""
    if hasattr(dictionnaire, 'get'):
        return dictionnaire.get(cle, '')
    return ''
