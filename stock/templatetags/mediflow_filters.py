from django import template
register = template.Library()

@register.filter
def to_and(value):
    try: return str(value).replace(' ', '')
    except Exception: return ''

@register.filter
def to_and_prix(value):
    try: return str(value).replace(',', '.')
    except Exception: return ''

@register.filter
def to_and_icon(value):
    return ''

@register.filter
def to_get_name_serveur(value):
    try:
        from pointvente.models import Serveur
        return Serveur.objects.get(pk=value).nom
    except Exception:
        return ''

@register.simple_tag
def say(lang=None, text=''):
    return text or ''

@register.simple_tag
def to_get_table_serveur(value, user=None):
    return ''
