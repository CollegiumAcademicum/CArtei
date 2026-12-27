"""Who opened which file (CArtei#253). Every view that serves a stored or
generated file writes one line on logger app.access, e.g.

    event=file_access user=ada_lovelace kind=document type=sepa_lastschriftmandat tenant=12 doc=40

`user` is the real login; while impersonating, `as` names the impersonated
account. Ids only, never file names: those can contain personal names."""
import logging
import re

logger = logging.getLogger("app.access")
_UNSAFE_LOGFMT_RE = re.compile(r"[\s\x00-\x1f\x7f]+")


def _clean(value) -> str:
    return _UNSAFE_LOGFMT_RE.sub("_", str(value))


def log_file_access(request, kind: str, **ids) -> None:
    impersonator = getattr(request, "impersonator", None)
    parts = [f"user={_clean((impersonator or request.user).username)}"]
    if impersonator:
        parts.append(f"as={_clean(request.user.username)}")
    parts.append(f"kind={_clean(kind)}")
    parts += [f"{key}={_clean(value)}" for key, value in ids.items()]
    logger.info("event=file_access %s", " ".join(parts))
