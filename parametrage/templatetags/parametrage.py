from django import template
from .equipe_medicale import get_equipe_medicale

# Créer une nouvelle instance de Library pour parametrage
register = template.Library()

# Enregistrer explicitement la fonction get_equipe_medicale
register.simple_tag(takes_context=True)(get_equipe_medicale)

# S'assurer que cette variable est disponible lors de l'import du module
__all__ = ['register']
