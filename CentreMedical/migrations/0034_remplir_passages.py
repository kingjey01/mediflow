"""Tâche 31 — étape 4 : référentiel des motifs et rattrapage des passages.

Deux mises à jour de données, dans cet ordre :

1. `creer_motifs` — les six motifs de passage. Ils sont créés ICI et pas
   seulement par la commande `seed_motif_passage`, pour que le rattrapage qui
   suit ait un motif à poser sur les passages historiques, quelle que soit
   l'installation.

2. `creer_passages` — un premier passage pour CHAQUE consultation existante,
   daté de sa date de création et portant une copie de ses signes vitaux. Sans
   cela, les consultations déjà en base n'auraient aucun passage : elles
   seraient absentes des listes de la réception, qui passent aux passages, et
   l'historique des venues serait troué.

Le motif posé est « Consultation initiale » : c'est bien ce que représentent ces
consultations — la première venue de leur épisode.
"""
from django.db import migrations

# (code, désignation) — mêmes valeurs que la commande `seed_motif_passage`.
MOTIFS = [
    ('CONSULTATION_INITIALE', 'Consultation initiale'),
    ('RESULTATS', "Récupération des résultats d'examens"),
    ('CONTROLE', 'Contrôle médical'),
    ('SUIVI', 'Suivi'),
    ('REEVALUATION', 'Réévaluation'),
    ('AUTRE', 'Autre'),
]

# Champs de signes vitaux recopiés de la consultation vers son premier passage.
CHAMPS_VITAUX = (
    'temperature', 'tention', 'poids', 'taille', 'pouls', 'saturation',
    'frequence_respiratoire', 'etat_general', 'niveau_douleur', 'niveau_urgence',
)


def creer_motifs(apps, schema_editor):
    """Crée les motifs manquants, sans toucher à ceux déjà présents."""
    MotifPassage = apps.get_model('CentreMedical', 'MotifPassage')
    crees = 0
    for idx, (code, designation) in enumerate(MOTIFS, start=1):
        _, nouveau = MotifPassage.objects.get_or_create(
            code=code,
            defaults={'designation': designation, 'ordre': idx, 'actif': True})
        crees += 1 if nouveau else 0
    print(f"\n  Motifs de passage : {crees} cree(s), "
          f"{MotifPassage.objects.count()} au total.")


def creer_passages(apps, schema_editor):
    """Un premier passage pour chaque consultation existante."""
    Consultation = apps.get_model('CentreMedical', 'Consultation')
    Passage = apps.get_model('CentreMedical', 'Passage')
    MotifPassage = apps.get_model('CentreMedical', 'MotifPassage')

    motif = MotifPassage.objects.filter(code='CONSULTATION_INITIALE').first()
    if motif is None:
        print("\n  ATTENTION : motif « Consultation initiale » absent, "
              "aucun passage cree.")
        return

    total = Consultation.objects.count()
    crees = 0
    for consult in Consultation.objects.all():
        # Idempotence : ne jamais empiler deux passages sur une consultation
        # qui en a déjà un (cas d'une migration rejouée sur base restaurée).
        if Passage.objects.filter(consultation=consult).exists():
            continue

        valeurs = {champ: getattr(consult, champ, None) for champ in CHAMPS_VITAUX}
        Passage.objects.create(
            consultation=consult,
            patient=consult.patient,
            motif=motif,
            # La date de la venue est celle de la consultation ; l'heure
            # d'arrivée du patient quand elle a été saisie (elle est NULL pour
            # la plupart : le champ n'était pas systématiquement rempli).
            date_arrivee=consult.created_at.date() if consult.created_at else None,
            heure_arrivee=(consult.patient.heure_arrivee
                           if consult.patient else None),
            medecin=consult.medecin,
            infirmiere=consult.infirmiere,
            user=consult.user,
            sirccussal=consult.sirccussal,
            **valeurs,
        )
        crees += 1

    print(f"\n  Passages : {crees} cree(s) pour {total} consultation(s). "
          f"Consultations sans passage : "
          f"{Consultation.objects.filter(passages__isnull=True).count()}.")
    print("  Les signes vitaux de chaque consultation ont ete recopies sur son "
          "premier passage ; ceux de la consultation restent en place.")


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0033_passages_patient'),
    ]

    operations = [
        migrations.RunPython(creer_motifs, migrations.RunPython.noop),
        # Le rattrapage n'est pas annulé en marche arrière : après coup, un
        # passage issu de la migration est indiscernable d'un passage réel, et
        # les supprimer détruirait des données de soin. Revenir en arrière sur
        # le schéma (0033) emporte de toute façon la table.
        migrations.RunPython(creer_passages, migrations.RunPython.noop),
    ]
