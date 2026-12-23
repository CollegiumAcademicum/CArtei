"""Who may change a tenant's email in CArtei (CArtei#230).

FreeIPA `mail` is the source of truth while the tenant has an account
(cartei_deployment/identity.md → "Email: FreeIPA is the source of truth"); the tenant changes it
themselves on the Keycloak account page (the federation writes it to FreeIPA).

| account (FreeIPA)              | admin                | Mietverwaltung       | tenant            |
|--------------------------------|----------------------|----------------------|-------------------|
| active (exists; locked counts) | edit, write-through  | read-only            | link to account   |
| missing (unlinked / deleted)   | edit, local          | edit, local          | — (can't log in)  |
| unknown (LDAP down)            | edit, local + warning| edit, local + warning| link to account   |
"""

import logging

from django.utils import timezone

from app.ldap_utils import get_account_mail

logger = logging.getLogger(__name__)

ACTIVE, MISSING, UNKNOWN = "active", "missing", "unknown"


def account_state(tenant) -> str:
    """ACTIVE / MISSING / UNKNOWN for the tenant's intranet account; refreshes the
    tenant.email cache from FreeIPA on the way (one LDAP lookup, none if unlinked)."""
    if not tenant.intranet_uuid:
        return MISSING
    try:
        exists, mail = get_account_mail(tenant.intranet_uuid)
    except Exception as exc:
        logger.warning("Account lookup failed for tenant %s: %s", tenant.pk, exc)
        return UNKNOWN
    if not exists:
        return MISSING
    if mail:  # same as current_email(): confirmed now (history skips refreshed_at-only)
        tenant.email, tenant.email_refreshed_at = mail, timezone.now()
        tenant.save(update_fields=["email", "email_refreshed_at"])
    return ACTIVE


def may_edit_email(roles, state) -> bool:
    """Admins always; Mietverwaltung unless the account is active; tenants never."""
    if "admin" in roles:
        return True
    return "mietverwaltung" in roles and state != ACTIVE
