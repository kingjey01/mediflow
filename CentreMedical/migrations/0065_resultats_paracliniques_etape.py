# Tâche 94 — étape « Résultats examens paracliniques ».
#
# AJOUTE UNE COLONNE, ET RIEN D'AUTRE. Aucune donnée n'est lue ni réécrite :
# `default=False`, donc aucune étape existante ne devient « résultats » au
# déploiement. Le référentiel reste exactement tel qu'il était, et c'est à
# l'admin de désigner l'étape — même choix que la migration 0031 pour
# `paraclinique`, et pour la même raison : le nom d'une étape n'est pas garanti
# d'une base à l'autre, une migration ne peut donc pas la reconnaître de façon
# fiable, et marquer la mauvaise étape ferait apparaître un écran de résultats
# au mauvais moment du parcours.
#
# Les deux booléens sont INDÉPENDANTS et forment une paire :
#   `paraclinique`              -> où l'on DEMANDE les examens ;
#   `resultats_paracliniques`   -> où l'on en LIT les résultats.
# Une étape peut porter l'un, l'autre, ou les deux.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0064_examens_famille'),
    ]

    operations = [
        migrations.AddField(
            model_name='etapeconsultation',
            name='resultats_paracliniques',
            field=models.BooleanField(default=False, help_text="Étape où le médecin LIT les résultats de laboratoire et d'imagerie de la consultation, quel que soit l'endroit d'où les examens ont été demandés. Indépendant de « étape des examens paracliniques » : une étape peut prescrire, lire, ou faire les deux.", verbose_name="Étape des résultats d'examens paracliniques"),
        ),
    ]
