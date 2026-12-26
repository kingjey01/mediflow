"""Renomme les POSTES de travail : « Affectation » -> « Triage », « Infirmier » -> « Prise en charge ».

POURQUOI DANS LA DONNÉE, ET NON DANS LES GABARITS.

Le nom d'un poste n'est pas écrit en dur : il vient de `Flocation.designation`,
que lit le sélecteur de session (`user_roles` -> `sessions_affichage` ->
`{{ item.libelle }}`). Le renommer ici renomme donc le menu, le sélecteur de
poste et tous les écrans qui affichent le nom du poste — d'un seul coup, sans
toucher un seul gabarit et sans risquer d'en oublier un.

CE QUI N'EST PAS TOUCHÉ, ET POURQUOI :

  * `Flocation.location` — le CODE du poste ('AFFECTATION', 'INFIRMIER'). C'est
    lui que comparent les vues (`session_module == "AFFECTATION"`), les sessions
    et les permissions. Le renommer casserait tout ; seul le LIBELLÉ change ;
  * les textes qui parlent de l'affectation d'un PATIENT à un médecin
    (« Affectations du jour », « Affectation requise »). « Affectation » y
    désigne un acte, pas un poste — deux notions distinctes que le même mot
    recouvrait.

Réversible : la marche arrière remet les libellés d'origine.
"""
from django.db import migrations

# (code du poste, ancien libellé, nouveau libellé)
POSTES = (
    ('AFFECTATION', 'AFFECTATION', 'Triage'),
    ('INFIRMIER', 'INFIRMIER', 'Prise en charge'),
)


def renommer(apps, schema_editor):
    """Change le LIBELLÉ des postes, jamais leur code.

    On ne touche pas à `location` : c'est la clé primaire et le code comparé par
    les vues. On ne renomme que si le libellé est encore l'ancien, pour ne pas
    écraser un nom que quelqu'un aurait déjà personnalisé depuis l'admin.
    """
    Flocation = apps.get_model('parametrage', 'Flocation')
    for code, ancien, nouveau in POSTES:
        Flocation.objects.filter(location=code, designation=ancien).update(
            designation=nouveau)


def annuler(apps, schema_editor):
    """Remet les libellés d'origine."""
    Flocation = apps.get_model('parametrage', 'Flocation')
    for code, ancien, nouveau in POSTES:
        Flocation.objects.filter(location=code, designation=nouveau).update(
            designation=ancien)


class Migration(migrations.Migration):

    dependencies = [
        ('parametrage', '0003_sirccussal_societe'),
    ]

    operations = [
        migrations.RunPython(renommer, annuler),
    ]
