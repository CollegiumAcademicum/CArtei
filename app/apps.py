from django.apps import AppConfig


class CarteiAppConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "app"

    def ready(self):
        from app import checks, signals  # noqa: F401  (registers system checks, login/logout receivers)
