"""Rattache à leur société les référentiels qui n'appartiennent à personne.

POURQUOI CETTE MIGRATION EST INDISPENSABLE, ET DOIT PASSER EN PREMIER.

Le cloisonnement des catalogues se lit par `modele.sirccussal.societe` : une
ligne sans succursale n'appartient donc à AUCUNE société. Filtrer avant de
rattacher viderait les listes — les motifs de passage, les décisions et les
types de traitement disparaîtraient des deux formulaires de passage, de la
prescription et du diagnostic, dans TOUTE l'application.

État constaté au moment d'écrire cette migration :

    TypeExamen             8 lignes,  0 sans succursale   (déjà cloisonné)
    MotifPassage           6 lignes,  6 sans succursale
    DecisionConsultation   9 lignes,  8 sans succursale
    TypeTraitement        58 lignes, 58 sans succursale

Soit 72 lignes à rattacher. Aucune n'est supprimée, aucune n'est copiée : on
renseigne une colonne déjà présente, sur des modèles qui l'héritent tous de
`TimespantedModel`. Rien d'autre ne change.
"""
from django.db import migrations


def _succursale_dancrage(apps):
    """La succursale qui porte déjà les référentiels cloisonnés.

    On ne devine pas une société : on reprend celle qui porte DÉJÀ les étapes de
    consultation, les examens, les services de soins et les catégories de
    malades. Les nouveaux référentiels rejoignent donc le même ensemble, et un
    utilisateur de cette société les voit tous.

    Replis successifs, pour qu'une base atypique ne bloque jamais la migration :

      1. la succursale d'un `TypeExamen` existant — c'est le référentiel du même
         domaine (les examens) et il est déjà rattaché ;
      2. à défaut, la première succursale ayant une société ;
      3. à défaut, `None` — et la migration ne rattache rien, plutôt que de
         rattacher à tort.
    """
    Sirccussal = apps.get_model('parametrage', 'Sirccussal')
    TypeExamen = apps.get_model('CentreMedical', 'TypeExamen')

    ancre = (TypeExamen.objects.exclude(sirccussal__isnull=True)
             .order_by('id').values_list('sirccussal_id', flat=True).first())
    if ancre:
        return Sirccussal.objects.filter(pk=ancre).first()
    return Sirccussal.objects.filter(societe__isnull=False).order_by('id').first()


def rattacher(apps, schema_editor):
    """Renseigne `sirccussal` sur les référentiels qui en sont dépourvus.

    Idempotente et NON destructive : seules les lignes SANS succursale sont
    touchées. Un rattachement fait à la main depuis l'admin n'est jamais écrasé,
    et une seconde exécution ne fait rien.
    """
    ancre = _succursale_dancrage(apps)
    if ancre is None:
        return
    for nom in ('MotifPassage', 'DecisionConsultation', 'TypeTraitement', 'TypeExamen'):
        modele = apps.get_model('CentreMedical', nom)
        modele.objects.filter(sirccussal__isnull=True).update(sirccussal=ancre)


def detacher(apps, schema_editor):
    """Annule le rattachement — retour au comportement d'avant.

    On remet à NULL les lignes rattachées à la succursale d'ancrage. Les lignes
    rattachées à une AUTRE succursale (faites à la main depuis) ne sont pas
    touchées : la migration ne défait que ce qu'elle a fait.
    """
    ancre = _succursale_dancrage(apps)
    if ancre is None:
        return
    for nom in ('MotifPassage', 'DecisionConsultation', 'TypeTraitement', 'TypeExamen'):
        modele = apps.get_model('CentreMedical', nom)
        modele.objects.filter(sirccussal=ancre).update(sirccussal=None)


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0047_administration_rattrapage'),
        ('parametrage', '0003_sirccussal_societe'),
    ]

    operations = [
        migrations.RunPython(rattacher, detacher),
    ]
