# Tâche 97, §2 — affectation d'une demande d'imagerie à un médecin spécialiste.
#
# AJOUTE CINQ COLONNES NULLABLES, ET RIEN D'AUTRE. Aucune donnée n'est lue ni
# réécrite : les demandes déjà enregistrées gardent une affectation vide, et
# elles restent consultables et traitables comme avant (§2.E, dernière puce).
# C'est la condition qui rend la migration sûre sur une base en service.
#
# ÉCRITE À LA MAIN, et non par `makemigrations` : les cinq champs, leurs
# `on_delete` et leurs `related_name` sont posés ici un par un, ce qui rend la
# migration relisible sans avoir à la confronter au modèle. Le contenu est celui
# que `makemigrations` aurait produit.
#
# POURQUOI `SET_NULL` PARTOUT : désactiver une fiche praticien, ou supprimer un
# compte, ne doit jamais emporter l'historique des demandes d'examen. La demande
# reste, son affectation devient vide — et l'écran le dit plutôt que d'inventer.

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0066_but_examen_demande'),
    ]

    operations = [
        migrations.AddField(
            model_name='exameffectuez',
            name='specialiste',
            # Une FICHE praticien, pas un compte : c'est le médecin qui répond
            # du résultat. Le poste « spécialiste » (§2.A) désigne qui est
            # habilitable ; cette clé désigne qui a été choisi.
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='examens_affectes',
                to='CentreMedical.medecin',
                verbose_name='Spécialiste affecté'),
        ),
        migrations.AddField(
            model_name='exameffectuez',
            name='urgence',
            # MÊME BARÈME QUE LES CONSULTATIONS : un seul vocabulaire d'urgence
            # dans l'application, donc une seule échelle à lire pour le médecin.
            field=models.CharField(
                blank=True, null=True, max_length=10,
                choices=[('FAIBLE', 'Faible'), ('MOYEN', 'Moyen'), ('ELEVE', 'Élevé')],
                verbose_name="Niveau d'urgence"),
        ),
        migrations.AddField(
            model_name='exameffectuez',
            name='commentaire_affectation',
            # La parole de l'AFFECTATEUR. Distincte de `comment`, qui reste
            # celle du médecin demandeur : les deux se lisent côte à côte.
            field=models.CharField(
                blank=True, null=True, max_length=250,
                verbose_name="Commentaire d'affectation"),
        ),
        migrations.AddField(
            model_name='exameffectuez',
            name='affecte_par',
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='+',
                to='parametrage.customuser',
                verbose_name='Affecté par'),
        ),
        migrations.AddField(
            model_name='exameffectuez',
            name='date_affectation',
            field=models.DateTimeField(
                blank=True, null=True,
                verbose_name="Date d'affectation"),
        ),
    ]
