# Tâche 105, §2 — « Établissement » sur la demande d'examen : Interne/Externe.
#
# AJOUTE UNE COLONNE NON NULLABLE, AVEC UNE VALEUR PAR DÉFAUT.
#
# C'est ici la bonne façon de faire, et elle diffère des champs ajoutés
# récemment (`but`, `specialiste`, …) qui étaient NULLABLES : ceux-là
# représentaient une information ABSENTE sur les demandes antérieures, qu'on ne
# pouvait pas inventer. L'établissement, lui, a une valeur par défaut que la
# tâche impose — « Interne » —, et la migration renseigne donc les demandes
# existantes D'UN COUP.
#
# L'ALTERNATIVE — `null=True` avec un repli à chaque lecture — aurait laissé la
# base dans un état où le champ est vide alors que l'application prétend qu'il
# vaut « Interne ». Deux vérités pour une même information, et l'écart se serait
# vu le jour où un rapport imprimerait autre chose que l'écran.
#
# AUCUNE DONNÉE MÉDICALE N'EST TOUCHÉE : la valeur ajoutée ne change ni la
# famille de l'examen, ni son type, ni son circuit de traitement (§2, dernière
# partie). Le laboratoire et l'imagerie ne lisent pas ce champ.
#
# ÉCRITE À LA MAIN : le contenu est celui que `makemigrations` aurait produit.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0068_postes_imagerie'),
    ]

    operations = [
        migrations.AddField(
            model_name='exameffectuez',
            name='etablissement',
            field=models.CharField(
                choices=[('INTERNE', 'Interne'), ('EXTERNE', 'Externe')],
                default='INTERNE',
                help_text='Interne : réalisé dans le centre. Externe : confié à '
                          'un prestataire extérieur.',
                max_length=10,
                verbose_name='Établissement'),
        ),
    ]
