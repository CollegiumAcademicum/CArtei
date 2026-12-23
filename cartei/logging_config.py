"""Logging (CArtei#249): everything goes to stdout as logfmt (key=value), where
gunicorn's access lines go too. Podman hands it to journald on the VM; Alloy ships
the journal to Loki on the monitoring VM (ca_intranet#35). No timestamp here:
journald adds one. app.* logs at INFO; app events start with event=<name>:

    level=INFO logger=app.access event=file_access user=ada kind=document tenant=12 doc=40
    level=WARNING logger=app.security event=permission_denied user=ada method=GET path=/tenants/12/

Never log personal data beyond usernames and ids (conventions §6)."""

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"logfmt": {"format": "level=%(levelname)s logger=%(name)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "logfmt"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
    "loggers": {
        "django": {"level": "WARNING"},
        "django.request": {"level": "ERROR"},
        "app": {"level": "INFO"},
    },
}
