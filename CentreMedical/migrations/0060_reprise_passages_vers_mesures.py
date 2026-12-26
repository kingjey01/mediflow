"""Reprise des passages DÉJÀ enregistrés dans la feuille de surveillance.

N'AJOUTE QUE DES LIGNES. Aucun passage n'est modifié, aucun champ n'est touché,
rien n'est supprimé : les constantes restent là où elles étaient (`Passage`), et
la feuille de surveillance reçoit sa propre copie. Un déploiement qui se passe
mal se contente donc de laisser la nouvelle table vide — il ne peut pas abîmer
les données de production.

Le test appliqué est celui du signal (`signaux.a_des_mesures_a_relever`) : les
cinq mesures que la feuille reprend, et pas les « 0 » que le formulaire de
réception envoie quand rien n'a été saisi. Un passage sans constante réelle ne
produit pas de ligne — une feuille pleine de lignes vides ne se lit pas.

`ignore_conflicts` : la contrainte `uniq_mesure_pour_passage` rend la reprise
rejouable. Rejouer cette migration ne duplique rien.

L'inverse est volontairement sans effet (`noop`) : on ne « défait » pas une
reprise de données médicales, on la laisse en place.
"""

from django.db import migrations

# Doit rester aligné sur `signaux.CHAMPS_RELEVES` et `Passage.CONSTANTES_PLACEHOLDER`.
# Recopiés ici parce qu'une migration de données ne peut pas appeler les méthodes
# du modèle vivant : elle lit des modèles HISTORISÉS, figés à cet instant.
CHAMPS_RELEVES = ('temperature', 'tention', 'pouls',
                  'frequence_respiratoire', 'saturation')
PLACEHOLDER = frozenset(('0', '0.0', '0,0', '0/0'))

TAILLE_LOT = 500


def _a_relever(passage):
    for champ in CHAMPS_RELEVES:
        valeur = str(getattr(passage, champ, '') or '').strip()
        if not valeur:
            continue
        if champ in ('temperature', 'tention') and valeur in PLACEHOLDER:
            continue
        return True
    return False


def reprendre(apps, schema_editor):
    Passage = apps.get_model('CentreMedical', 'Passage')
    Mesure = apps.get_model('CentreMedical', 'MesureSignesVitaux')

    lot = []
    for passage in Passage.objects.all().iterator():
        if not _a_relever(passage):
            continue
        lot.append(Mesure(
            passage_id=passage.pk,
            origine='PASSAGE',
            patient_id=passage.patient_id,
            consultation_id=passage.consultation_id,
            medecin_id=passage.medecin_id,
            infirmiere_id=passage.infirmiere_id,
            # La société vient du PASSAGE, jamais de l'utilisateur : une reprise
            # n'a pas de requête, et une mesure se rattacherait sinon à la
            # mauvaise société — donc disparaîtrait des écrans cloisonnés.
            sirccussal_id=passage.sirccussal_id,
            date=passage.date_arrivee,
            heure=passage.heure_arrivee,
            temperature=passage.temperature,
            tention=passage.tention,
            pouls=passage.pouls,
            frequence_respiratoire=passage.frequence_respiratoire,
            saturation=passage.saturation,
        ))
        if len(lot) >= TAILLE_LOT:
            Mesure.objects.bulk_create(lot, ignore_conflicts=True, batch_size=TAILLE_LOT)
            lot = []

    if lot:
        Mesure.objects.bulk_create(lot, ignore_conflicts=True, batch_size=TAILLE_LOT)


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0059_mesuresignesvitaux_and_more'),
    ]

    operations = [
        migrations.RunPython(reprendre, migrations.RunPython.noop),
    ]
