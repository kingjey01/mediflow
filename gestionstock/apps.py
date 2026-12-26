from django.apps import AppConfig


class GestionstockConfig(AppConfig):
    # Aligné sur la production, où cette valeur a produit la migration
    # `0003_alter_ddddd_id_alter_delaiinventaire_id_and_more` (22 modèles
    # convertis en BigAutoField le 03/09). Sans elle, `makemigrations` local
    # voit une différence entre les modèles (AutoField) et l'état des
    # migrations (BigAutoField) et génère un fichier divergent à chaque fois —
    # c'est exactement ce qui a cassé le graphe de production.
    #
    # NE PAS l'ajouter à `pointvente/apps.py` : la production ne l'a pas, ses
    # modèles restent en AutoField (avertissements W042 dans ses journaux).
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'gestionstock'
