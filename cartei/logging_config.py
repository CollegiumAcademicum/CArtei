"""Logging: everything goes to stdout, where gunicorn's own logs go too (podman
collects it; destination and retention: CArtei#249). The root handler takes all
loggers; app.* logs at INFO, so lines like app.access (CArtei#253) are kept."""

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
    "loggers": {
        "django": {"level": "WARNING"},
        "django.request": {"level": "ERROR"},
        "app": {"level": "INFO"},
    },
}
