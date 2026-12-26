from django.apps import AppConfig


class CentremedicalConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'CentreMedical'

    def ready(self):
        # Branche la copie automatique des constantes d'un passage vers la
        # feuille de surveillance (voir `signaux.py`). L'import est fait ICI et
        # non au niveau du module : à ce stade les modèles sont chargés.
        from . import signaux  # noqa: F401
