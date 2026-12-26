from django import template
from django.contrib.auth.models import User
from parametrage.models import CustomUser, Flocation

register = template.Library()

@register.simple_tag(takes_context=True)
def get_equipe_medicale(context):
    """
    Récupère les informations détaillées sur l'équipe médicale
    selon les affectations des utilisateurs pour la succursale courante
    """
    request = context.get('request')
    if not request or not request.user.is_authenticated:
        return []

    # Récupérer les utilisateurs de la succursale avec leurs affectations
    utilisateurs_equipe = CustomUser.objects.filter(
        surcu=request.user.surcu,
        affectation__isnull=False
    ).distinct()

    equipe_medicale = []

    for user in utilisateurs_equipe:
        # Déterminer les rôles selon les affectations
        roles = []
        couleurs = []

        for aff in user.affectation.all():
            if 'pharmacie' in aff.designation.lower() or aff.typelocation == 'P':
                roles.append('Pharmacien')
                couleurs.append('success')
            elif 'labo' in aff.designation.lower() or 'laboratoire' in aff.designation.lower():
                roles.append('Laborantin')
                couleurs.append('info')
            elif 'accueil' in aff.designation.lower() or 'reception' in aff.designation.lower():
                roles.append('Réceptionniste')
                couleurs.append('warning')
            else:
                roles.append('Médecin')
                couleurs.append('primary')

        # Prendre le rôle principal (le premier trouvé)
        role_principal = roles[0] if roles else 'Non défini'
        couleur_principale = couleurs[0] if couleurs else 'secondary'

        equipe_medicale.append({
            'utilisateur': user,
            'role': role_principal,
            'couleur': couleur_principale,
            'affectations': [aff.designation for aff in user.affectation.all()]
        })

    return equipe_medicale
