import os

from gunicorn.glogging import Logger

bind = "0.0.0.0:8000"
worker_class = "gthread"
workers = int(os.environ.get("GUNICORN_WORKERS", "2"))
threads = int(os.environ.get("GUNICORN_THREADS", "4"))
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "30"))
loglevel = os.environ.get("GUNICORN_LOG_LEVEL", "info")
accesslog = "-"
errorlog = "-"
worker_tmp_dir = "/dev/shm"

# One logfmt line per request (CArtei#249). Path without the query string: search
# terms can hold names. No client IP: the app only ever sees Caddy's.
access_log_format = 'level=INFO logger=gunicorn.access event=request method=%(m)s path="%(U)s" status=%(s)s bytes=%(B)s ms=%(M)s ua="%(a)s"'

HEALTH_PATHS = ("/version",)


class AccessLogger(Logger):
    """Skips health checks (compose healthcheck, Beszel): every few seconds
    they would fill the journal and drown the real requests."""

    def access(self, resp, req, environ, request_time):
        if environ.get("PATH_INFO", "").rstrip("/") in HEALTH_PATHS:
            return
        super().access(resp, req, environ, request_time)


logger_class = AccessLogger
