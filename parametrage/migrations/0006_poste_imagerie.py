"""Crée le POSTE de travail « Imagerie médicale » (tâche 71).

L'imagerie était jusqu'ici rendue sur l'écran du laboratoire, faute d'un poste
propre : la famille de l'examen (`TypeExamen.famille`) suffisait à distinguer
les lignes, mais aucun utilisateur ne pouvait être affecté à l'imagerie, donc le
menu ne pouvait pas se scinder en deux.

La ligne créée porte le CODE `IMAGERIE` — c'est lui que comparent les vues, la
session et le menu (`session_module == "IMAGERIE"`), et il doit correspondre à
l'entrée ajoutée dans `POSTES_ACTIFS` (`stock/contexts.py`). Le libellé, lui,
est purement affiché, et reste modifiable depuis l'admin.

`get_or_create` et non `create` : sur une base où le poste aurait déjà été créé
depuis l'admin, la migration ne doit pas échouer sur une clé dupliquée.
`typelocation='M'` comme les autres postes de travail (voir `seed_production`).

Réversible : la marche arrière ne supprime la ligne que si aucun compte ne
l'utilise, pour ne jamais détacher des utilisateurs en silence.
"""
from django.db import migrations

CODE = 'IMAGERIE'
LIBELLE = 'Imagerie médicale'


def creer(apps, schema_editor):
    Flocation = apps.get_model('parametrage', 'Flocation')
    Flocation.objects.get_or_create(
        location=CODE,
        defaults={'designation': LIBELLE, 'typelocation': 'M'})


def annuler(apps, schema_editor):
    Flocation = apps.get_model('parametrage', 'Flocation')
    CustomUser = apps.get_model('parametrage', 'CustomUser')
    poste = Flocation.objects.filter(location=CODE).first()
    if poste is None:
        return
    # Ne jamais retirer un poste encore affecté : cela détacherait des comptes
    # sans que personne ne l'ait demandé.
    if CustomUser.objects.filter(affectation=poste).exists():
        return
    poste.delete()


class Migration(migrations.Migration):

    dependencies = [
        ('parametrage', '0005_flocation_libelle_admin'),
    ]

    operations = [
        migrations.RunPython(creer, annuler),
    ]
