# TÂCHE 147 — normalisation des libellés HISTORIQUES en MAJUSCULES.
#
# Aucun produit n'est créé ni supprimé, aucune relation (mouvements, lots,
# prescriptions, ventes) n'est touchée : seuls les champs d'AFFICHAGE sont
# réécrits. `article` (identifiant technique), les codes et les références
# restent inchangés — eux seuls sont sensibles à la casse.
from django.db import migrations


CHAMPS = ('designation', 'libemballagea', 'libemballagee', 'libemballageu')


def normaliser(apps, schema_editor):
    Farticle = apps.get_model('gestionstock', 'Farticle')
    a_modifier = []
    for article in Farticle.objects.only('article', *CHAMPS).iterator(chunk_size=1000):
        change = False
        for nom in CHAMPS:
            valeur = getattr(article, nom, None)
            if valeur and valeur != valeur.upper():
                setattr(article, nom, valeur.upper())
                change = True
        if change:
            a_modifier.append(article)
    if a_modifier:
        Farticle.objects.bulk_update(a_modifier, list(CHAMPS), batch_size=500)


def retour(apps, schema_editor):
    # La casse d'origine n'est pas conservée : une normalisation d'affichage
    # n'a pas de retour arrière fiable, et aucune donnée n'est perdue.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('gestionstock', '0015_backfill_lots'),
    ]

    operations = [
        migrations.RunPython(normaliser, retour),
    ]
