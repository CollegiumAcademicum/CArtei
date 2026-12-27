import os
import re

from gunicorn.glogging import Logger

bind = "0.0.0.0:8000"
worker_class = "gthread"
workers = int(os.environ.get("GUNICORN_WORKERS", "2"))
threads = int(os.environ.get("GUNICORN_THREADS", "4"))
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "30"))
max_requests = int(os.environ.get("GUNICORN_MAX_REQUESTS", "1000"))
max_requests_jitter = int(os.environ.get("GUNICORN_MAX_REQUESTS_JITTER", "100"))
loglevel = os.environ.get("GUNICORN_LOG_LEVEL", "info")
accesslog = "-"
errorlog = "-"
worker_tmp_dir = "/dev/shm"

# One logfmt line per request (CArtei#249). Path without the query string: search
# terms can hold names. No client IP: the app only ever sees Caddy's.
access_log_format = 'level=INFO logger=gunicorn.access event=request method=%(m)s path="%(U)s" status=%(s)s bytes=%(B)s ms=%(M)s ua="%(a)s"'

HEALTH_PATHS = ("/version",)
_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{24,}")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")


def _safe_logfmt(value: str) -> str:
    """Escape quotes, backslashes, and control chars so user-controlled headers
    (User-Agent) or paths cannot inject fake logfmt fields into Loki."""
    cleaned = _CTRL_RE.sub(" ", str(value))
    return cleaned.replace("\\", "\\\\").replace('"', '\\"')


class AccessLogger(Logger):
    """Skips health checks (compose healthcheck, Beszel), sanitizes logfmt
    quoted values, and redacts long token-like path segments (matching Caddy)."""

    def atoms(self, resp, req, environ, request_time):
        atoms = super().atoms(resp, req, environ, request_time)
        atoms["U"] = _safe_logfmt(_TOKEN_RE.sub("_", str(atoms.get("U", ""))))
        atoms["a"] = _safe_logfmt(str(atoms.get("a", "")))
        return atoms

    def access(self, resp, req, environ, request_time):
        if environ.get("PATH_INFO", "") in ("/version", "/version/"):
            return
        super().access(resp, req, environ, request_time)


logger_class = AccessLogger
