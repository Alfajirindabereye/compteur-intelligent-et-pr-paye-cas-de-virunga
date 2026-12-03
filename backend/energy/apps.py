from django.apps import AppConfig


class EnergyConfig(AppConfig):
    name = "energy"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from . import checks  # noqa: F401  (enregistre les contrôles de mise en production)
