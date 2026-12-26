# Tâche 96 — « But de l'examen » sur la demande.
#
# AJOUTE UNE COLONNE NULLABLE, ET RIEN D'AUTRE. Aucune donnée n'est lue ni
# réécrite : les demandes déjà enregistrées gardent `but = NULL`, et l'écran du
# Laboratoire affiche une ligne vide plutôt qu'une valeur inventée. C'est la
# condition posée par la tâche (§5 : « vérifier que les anciennes demandes sans
# but continuent de fonctionner normalement »).
#
# POURQUOI UN CHAMP DE PLUS, et non une réutilisation de `comment` : les deux
# portent des informations différentes. `comment` est une INSTRUCTION DE
# PRÉLÈVEMENT (« à jeun »), `but` une INTENTION CLINIQUE (« éliminer une
# anémie »). Les fusionner obligerait le laboratoire à démêler les deux dans un
# seul texte, et perdrait l'un des deux dès qu'un médecin n'écrirait que l'autre.
#
# Ni `Examens.val_normal` ni `ResultatPatient` ne portent cette notion : la
# « valeur normale » appartient au CATALOGUE et le résultat au laboratoire. Il
# n'y a donc aucun doublon de champ ou de modèle (tâche 96, §4).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0065_resultats_paracliniques_etape'),
    ]

    operations = [
        migrations.AddField(
            model_name='exameffectuez',
            name='but',
            field=models.CharField(blank=True, max_length=250, null=True, verbose_name="But de l'examen"),
        ),
    ]
