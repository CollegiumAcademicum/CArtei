"""Who opened which file (CArtei#253). Every view that serves a stored or
generated file writes one line on logger app.access, e.g.

    event=file_access user=ada_lovelace kind=document type=sepa_lastschriftmandat tenant=12 doc=40

`user` is the real login; while impersonating, `as` names the impersonated
account. Ids only, never file names: those can contain personal names."""
import logging

logger = logging.getLogger("app.access")


def log_file_access(request, kind: str, **ids) -> None:
    impersonator = getattr(request, "impersonator", None)
    parts = [f"user={(impersonator or request.user).username}"]
    if impersonator:
        parts.append(f"as={request.user.username}")
    parts.append(f"kind={kind}")
    parts += [f"{key}={value}" for key, value in ids.items()]
    logger.info("event=file_access %s", " ".join(parts))
