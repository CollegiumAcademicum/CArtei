"""Colour/state logic for the confidentiality_clearance grant (#65)."""
import re
from collections.abc import Iterable

from django.conf import settings
from django.db import transaction
from django.utils.timezone import now
from django.utils.translation import gettext, gettext_noop

from app.ldap_utils import (  # noqa: F401  (single patch site for views/tests)
    ClearanceIPAError,
    add_clearance_member,
    clearance_member_uuids,
    is_clearance_member,
    remove_clearance_member,
)
from app.models import ClearanceAction, ConfidentialityClearanceEvent, Tenant, VertraulichkeitserklaerungDocument

GREEN, YELLOW, RED, BLACK, UNKNOWN = "green", "yellow", "red", "black", "unknown"

STATUS_TEXT = {
    GREEN: gettext_noop("Freigegeben: in Gruppe confidentiality_clearance, Erklärung bestätigt"),
    YELLOW: gettext_noop("Erklärung liegt vor, wartet auf Bestätigung"),
    RED: gettext_noop("Keine Freigabe: weder Gruppe noch Erklärung"),
    BLACK: gettext_noop("Inkonsistent: Gruppe ohne bestätigte Erklärung oder bestätigte Erklärung ohne Gruppe"),
    UNKNOWN: gettext_noop("Gruppenstatus unbekannt (LDAP nicht erreichbar)"),
}
_COLOUR_NAME = {GREEN: gettext_noop("Grün"), YELLOW: gettext_noop("Gelb"), RED: gettext_noop("Rot"),
                BLACK: gettext_noop("Schwarz"), UNKNOWN: gettext_noop("Grau")}


def legend() -> list[tuple[str, str]]:
    """(colour name, meaning) per status, for the .ca-hint legend on the tenant page."""
    return [(gettext(_COLOUR_NAME[c]), gettext(text)) for c, text in STATUS_TEXT.items()]


def tooltip(colour: str) -> str:
    """Hover text for the VE pill: current status first, then the full legend (one per line)."""
    lines = "\n".join(f"{name}: {text}" for name, text in legend())
    return f"{gettext('Vertraulichkeitserklärung')} – {gettext(STATUS_TEXT[colour])}\n\n{lines}"


def clearance_color(in_group: bool | None, approved: bool, pending: bool) -> str:
    if in_group is None:
        return UNKNOWN
    if in_group and approved:
        return GREEN
    if in_group or approved:
        return BLACK
    return YELLOW if pending else RED


def confirm_name_for(tenant: Tenant) -> str:
    """The exact name a granter must type (and is shown) to confirm a grant."""
    return f"{tenant.first_name.strip()} {tenant.last_name.strip()}".strip()


def approved_doc_ids(doc_ids: Iterable[int]) -> set[int]:
    """Doc ids among doc_ids with a GRANT event. Callers filter out revoked docs."""
    return set(
        ConfidentialityClearanceEvent.objects
        .filter(document_id__in=list(doc_ids), action=ClearanceAction.GRANT)
        .values_list("document_id", flat=True)
    )


def is_granter(user) -> bool:
    names = set(user.groups.values_list("name", flat=True))
    return bool(names.intersection(settings.TENANT_ROLE_GROUPS["granter"]))


def grant(tenant: Tenant, doc: VertraulichkeitserklaerungDocument, actor: Tenant) -> str:
    """Log the event and add the tenant to the IPA group as one unit.

    The DB write goes first inside the transaction and IPA last: an IPA failure
    (ClearanceIPAError) rolls the event back, a DB failure never reaches IPA.
    """
    already = ConfidentialityClearanceEvent.objects.filter(
        document=doc, action=ClearanceAction.GRANT
    ).exists()
    action = ClearanceAction.REGRANT if already else ClearanceAction.GRANT
    with transaction.atomic():
        ConfidentialityClearanceEvent.objects.create(
            tenant=tenant, document=doc, action=action, actor=actor, created_at=now()
        )
        add_clearance_member(tenant.intranet_username)
    return action


def revoke(tenant: Tenant, doc: VertraulichkeitserklaerungDocument, actor: Tenant, note: str) -> bool:
    """Remove the tenant from the IPA group, revoke the doc, log the event.

    DB writes first, IPA last, in one transaction (see grant): a ClearanceIPAError
    rolls the revoke back. Returns True if another non-revoked approved VE of the
    tenant remains (the group was removed anyway).
    """
    with transaction.atomic():
        type(doc).objects.filter(pk=doc.pk).update(revoked_at=now(), revoked_by_id=actor.pk, revoked_note=note)
        ConfidentialityClearanceEvent.objects.create(
            tenant=tenant, document=doc, action=ClearanceAction.REVOKE, actor=actor, created_at=now()
        )
        if tenant.intranet_username:
            remove_clearance_member(tenant.intranet_username)
    others = (
        VertraulichkeitserklaerungDocument.objects
        .filter(tenant=tenant, revoked_at__isnull=True).exclude(pk=doc.pk)
        .values_list("pk", flat=True)
    )
    return bool(approved_doc_ids(others))


# Page state across the grant round trip (native submit, maybe via Keycloak's
# passkey step-up): the granter lands back at the same scroll position with the
# same cards open, and after a successful step-up the grant dialog reopens with
# the typed name.
_RESUME_KEY = "clearance_resume"
# "<number of <details> on the page>:<indices of the open ones>", e.g. "9:0,3,4".
_OPEN_STATE = re.compile(r"\d{1,4}:(\d{1,4}(,\d{1,4})*)?")


def remember_position(request, tenant_pk: int, scroll_y, grant_url: str | None = None,
                      open_state: str | None = None) -> bool:
    """Store where the granter was; False if the form sent no usable position."""
    try:
        y = max(0, min(int(scroll_y), 10**6))
    except (TypeError, ValueError):
        return False
    if not (open_state and len(open_state) <= 2000 and _OPEN_STATE.fullmatch(open_state)):
        open_state = None
    request.session[_RESUME_KEY] = {"tenant": tenant_pk, "scroll_y": y,
                                    "grant_url": grant_url, "open_state": open_state}
    return True


def pop_resume(request, tenant_pk: int, stepped_up: bool) -> dict | None:
    """The stored position for this tenant page (one use); grant_url only survives
    when the passkey step-up actually succeeded."""
    resume = request.session.pop(_RESUME_KEY, None)
    if not resume or resume.get("tenant") != tenant_pk:
        return None
    if not stepped_up:
        resume["grant_url"] = None
    return resume
