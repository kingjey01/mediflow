# Tâche 97, §2 — les deux postes de l'affectation en imagerie.
#
# CRÉE DEUX LIGNES `Flocation`, ET RIEN D'AUTRE. Un « poste » est déjà le
# mécanisme d'habilitation du projet : le compte le porte
# (`CustomUser.affectation`), et `session_active` le revalide à chaque requête.
# Il n'y a donc aucun modèle ni aucune permission à ajouter — seulement les deux
# postes qui manquaient :
#
#   AFFECTATION_IMAGERIE : répartit les demandes d'imagerie de toute la société ;
#   SPECIALISTE          : peut recevoir une demande d'imagerie à traiter.
#
# `get_or_create` : la migration est REJOUABLE sans créer de doublon, et si l'un
# des deux postes existe déjà — créé à la main dans l'admin, ou renommé depuis —
# elle ne le touche pas. Le libellé n'est posé qu'à la création, jamais réécrit :
# renommer un poste à l'écran ne doit pas être annulé par une migration.
#
# AUCUN COMPTE N'EST AFFECTÉ ICI. Qui est affectateur, et qui est spécialiste,
# reste une décision d'administration : la migration ouvre les postes, elle ne
# distribue aucun droit (§2.A).

from django.db import migrations

POSTES = (
    ('AFFECTATION_IMAGERIE', "Affectation imagerie"),
    ('SPECIALISTE', "Spécialiste"),
)


def creer_postes(apps, schema_editor):
    Flocation = apps.get_model('parametrage', 'Flocation')
    for code, libelle in POSTES:
        Flocation.objects.get_or_create(location=code,
                                        defaults={'designation': libelle})


def retirer_postes(apps, schema_editor):
    """Retour arrière : on NE SUPPRIME PAS les postes.

    Supprimer une ligne `Flocation` emporterait les affectations qui la portent,
    donc les accès de comptes réels — une migration ne défait pas des décisions
    d'administration. Le retour arrière enlève les colonnes de la 0067 ; ces deux
    lignes, elles, sont inoffensives si elles restent, et se retirent à la main
    le jour où on le décide.
    """
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('CentreMedical', '0067_affectation_imagerie'),
        ('parametrage', '0007_customuser_is_global'),
    ]

    operations = [
        migrations.RunPython(creer_postes, retirer_postes),
    ]
