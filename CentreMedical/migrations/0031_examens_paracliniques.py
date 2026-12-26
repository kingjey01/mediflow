"""Examens paracliniques — étape 2 de la tâche 31.

Trois champs, puis trois mises à jour de données pour que l'existant reste
cohérent :

1. `EtapeConsultation.paraclinique` — désigne l'étape où le médecin prescrit
   ses examens, sur le modèle du booléen `diagnostique` déjà présent. On marque
   « Examen clinique » si cette étape existe : c'est la plus proche du rôle.
2. `TypeExamen.famille` — Laboratoire ou Imagerie. La CATÉGORIE porte la
   famille, donc un nouvel examen hérite de la bonne sans rien ressaisir. La
   catégorie « Imagerie » bascule en Imagerie, toutes les autres restent en
   Laboratoire (le mot « Laboratoire » n'existe dans aucune désignation : ce sont
   des spécialités — Hématologie, Biochimie, …).
3. `ExamEffectuez.statut` — une demande n'est pas un examen fait. Les lignes qui
   ont DÉJÀ un résultat en base passent à REALISE ; toutes les autres restent
   DEMANDE. Sans ce rattrapage, les examens déjà traités repasseraient pour des
   demandes en attente et le laboratoire les reverrait à traiter.
"""
from django.db import migrations, models


def classer_etapes(apps, schema_editor):
    """Marque l'étape des examens paracliniques."""
    Etape = apps.get_model('CentreMedical', 'EtapeConsultation')
    cible = Etape.objects.filter(designation__iexact='Examen clinique')
    n = cible.update(paraclinique=True)
    if n:
        print(f"\n  Etape « Examen clinique » marquee pour les examens paracliniques ({n}).")
    else:
        print("\n  Aucune etape « Examen clinique » : a marquer depuis l'admin.")
    print("  Etapes actives existantes :", ', '.join(
        e.designation or '?' for e in Etape.objects.filter(actif=True).order_by('ordre', 'id')) or 'aucune')


def classer_categories(apps, schema_editor):
    """Imagerie -> IMAGERIE, tout le reste -> LABORATOIRE."""
    TypeExamen = apps.get_model('CentreMedical', 'TypeExamen')
    n_img = TypeExamen.objects.filter(designation__iexact='Imagerie').update(famille='IMAGERIE')
    n_lab = TypeExamen.objects.exclude(designation__iexact='Imagerie').update(famille='LABORATOIRE')
    print(f"\n  Categories classees : {n_img} en Imagerie, {n_lab} en Laboratoire.")


def statuer_demandes(apps, schema_editor):
    """Une demande qui a deja un resultat est REALISEE, pas DEMANDEE."""
    ExamEffectuez = apps.get_model('CentreMedical', 'ExamEffectuez')
    ResultatPatient = apps.get_model('CentreMedical', 'ResultatPatient')

    total = ExamEffectuez.objects.count()
    deja_traitees = set(
        ResultatPatient.objects.exclude(examEffect__isnull=True)
        .values_list('examEffect_id', flat=True))

    faites = 0
    for demande in ExamEffectuez.objects.all().only('id', 'statut'):
        if demande.id in deja_traitees:
            demande.statut = 'REALISE'
            demande.save(update_fields=['statut'])
            faites += 1

    print(f"\n  Demandes d'examen : {total} au total, "
          f"{faites} deja pourvues d'un resultat -> REALISE, "
          f"{total - faites} -> DEMANDE.")


def revenir(apps, schema_editor):
    """Marche arriere : on remet les statuts a DEMANDE.

    Les familles et le marquage d'etape ne sont pas annules : ce sont des
    corrections de referentiel, pas des donnees metier.
    """
    ExamEffectuez = apps.get_model('CentreMedical', 'ExamEffectuez')
    ExamEffectuez.objects.update(statut='DEMANDE')


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0030_familles_articles_et_rattachement'),
    ]

    operations = [
        migrations.AddField(
            model_name='etapeconsultation',
            name='paraclinique',
            field=models.BooleanField(default=False, help_text="Étape où le médecin prescrit ses examens de laboratoire et d'imagerie. Marquée par un booléen, comme l'étape diagnostic : renommer l'étape ne casse donc rien.", verbose_name='Étape des examens paracliniques'),
        ),
        migrations.AddField(
            model_name='exameffectuez',
            name='statut',
            field=models.CharField(choices=[('DEMANDE', 'Demandé'), ('EN_COURS', 'En cours'), ('REALISE', 'Réalisé')], default='DEMANDE', max_length=10, verbose_name='Statut de la demande'),
        ),
        migrations.AddField(
            model_name='typeexamen',
            name='famille',
            field=models.CharField(blank=True, choices=[('LABORATOIRE', 'Laboratoire'), ('IMAGERIE', 'Imagerie')], default='LABORATOIRE', max_length=15, null=True, verbose_name='Famille (Laboratoire / Imagerie)'),
        ),
        # Rattrapage des données AVANT les index : l'ordre n'a pas d'incidence
        # technique, mais le rapport s'affiche avant la fin des opérations.
        migrations.RunPython(classer_etapes, migrations.RunPython.noop),
        migrations.RunPython(classer_categories, migrations.RunPython.noop),
        migrations.RunPython(statuer_demandes, revenir),
        migrations.AddIndex(
            model_name='exameffectuez',
            index=models.Index(fields=['sirccussal', 'statut'], name='CentreMedic_sirccus_ac4bd1_idx'),
        ),
        migrations.AddIndex(
            model_name='typeexamen',
            index=models.Index(fields=['sirccussal', 'famille'], name='TypeExamen_sirccus_a806bf_idx'),
        ),
    ]
