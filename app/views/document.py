import datetime
import logging
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.timezone import localdate, now
from django.utils.translation import gettext
from django.views.decorators.http import require_POST

from app import clearance, signatories, stepup
from app.access_log import log_file_access
from app.models import (
    DOCUMENT_MODELS,
    DocumentType, Tenant, TenantRoomAssignment, VertraulichkeitserklaerungDocument,
)
from app.tenant_access import can_edit, document_readers, global_roles, viewer_roles
from app.document_generation import wohnungsgeberbescheinigung as wgb
from app.document_generation.mailbox_list import (
    MailboxListGenerationError, NoMailboxResidents, generate_mailbox_list,
)
from app.ldap_utils import FreeIPADisabled, refuse_on_staging
from app.uploads import upload_error
from app.views._shared import inline_file_response, shows_realname


logger = logging.getLogger(__name__)

def _caller(user):
    return Tenant.objects.filter(intranet_username=user.username).first()


def _fmt(d):
    return d.strftime("%Y-%m-%d") if d else "—"


def _signed_display(doc, dtype):
    """The signing date for the main column; Mietvertrag has no single one so
    show the renter's (both dates go into the detail block)."""
    if dtype == DocumentType.MIETVERTRAG.value:
        return _fmt(doc.renter_signed_at)
    return _fmt(doc.signed_at)


def _detail(doc, dtype):
    """Type-specific fields as (label, value) pairs for the expandable row. A
    value that is a Tenant is rendered as a link by the template (its .pk is
    truthy); plain strings render as text."""
    if dtype == DocumentType.MIETVERTRAG.value:
        return [
            ("Mietende Person unterschrieben", _fmt(doc.renter_signed_at)),
            ("GmbH unterschrieben", _fmt(doc.company_signed_at)),
            ("GmbH-Unterzeichnende", doc.company_signed_by),
        ]
    if dtype == DocumentType.SEPA_LASTSCHRIFTMANDAT.value:
        return [
            ("Mandatsreferenz", doc.mandatsreferenz),
            ("Kontoinhaberin", doc.kontoinhaber),
            ("Bank", doc.bank_name),
            ("IBAN", doc.iban),
            ("BIC", doc.bic),
        ]
    if dtype == DocumentType.BESCHEID_AUSBILDUNGSSTELLE.value:
        return [("Unterzeichnet von", doc.signed_by)]
    return []


def _row(doc, dtype, label, tenant, download_url):
    return {
        "tenant": tenant,
        "type_key": dtype,
        "type_label": label,
        "doc_pk": doc.pk,
        "file_name": doc.file_name,
        "signed": _signed_display(doc, dtype),
        "uploaded_at": doc.uploaded_at,
        "uploaded_by": doc.uploaded_by,
        "revoked": doc.revoked_at is not None,
        "pending": False,  # set for unapproved VEs in list_documents
        "revoked_at": _fmt(doc.revoked_at),
        "revoked_by": doc.revoked_by if doc.revoked_by_id else None,
        "revoked_note": doc.revoked_note or "",
        "detail": _detail(doc, dtype),
        "download_url": download_url,
    }


# Extra FKs to select_related per per-tenant type (avoids N+1 on the signer).
_TENANT_DOC_SIGNER_REL = {
    DocumentType.MIETVERTRAG.value: "company_signed_by",
    DocumentType.BESCHEID_AUSBILDUNGSSTELLE.value: "signed_by",
}


@login_required
def list_documents(request):
    """Cross-tenant overview of every document the caller may read, gated per
    type like the download view. Rendered as one client-side-filtered table,
    same UX as tenant_list."""
    roles = set(global_roles(request.user))
    rows = []
    types_seen = {}  # type_key -> label, for the Typ filter dropdown

    for dtype, model in DOCUMENT_MODELS.items():
        if not (document_readers(dtype) & roles):
            continue
        label = DocumentType(dtype).label
        types_seen[dtype] = label
        rel = ["tenant", "uploaded_by", "revoked_by"]
        if dtype in _TENANT_DOC_SIGNER_REL:
            rel.append(_TENANT_DOC_SIGNER_REL[dtype])
        for doc in model.objects.select_related(*rel):
            rows.append(_row(doc, dtype, label, doc.tenant, reverse(
                "document_download",
                kwargs={"pk": doc.tenant_id, "document_type": dtype, "doc_pk": doc.pk})))

    # A live VE only counts once a granter confirmed it (GRANT event, #65).
    ve_rows = [r for r in rows if r["type_key"] == DocumentType.VERTRAULICHKEITSERKLAERUNG and not r["revoked"]]
    if ve_rows:
        approved = clearance.approved_doc_ids(r["doc_pk"] for r in ve_rows)
        for r in ve_rows:
            r["pending"] = r["doc_pk"] not in approved

    rows.sort(key=lambda r: r["uploaded_at"], reverse=True)
    # ponytail: loads every readable row unpaginated, like tenant_list; add
    # Django's Paginator if cross-tenant volume gets slow.
    return render(request, "app/document_list.html", {
        "rows": rows,
        "doc_types": sorted(types_seen.items(), key=lambda kv: kv[1]),
        "total": len(rows),
        "can_generate_forms": can_edit(roles, "briefkastenliste"),
        "show_realname": shows_realname(roles),
    })


def _not_a_signer(signer, day):
    return gettext(
        "%(name)s durfte am %(date)s nicht für die GmbH unterschreiben "
        "(Admin → Geschäftsführung)."
    ) % {"name": f"{signer.first_name} {signer.last_name}".strip(), "date": day.isoformat()}


# Extra POST fields per per-tenant document type. Most carry a single signed_at.
#   dates  -> date columns (required ISO dates)
#   text   -> required non-empty text columns (e.g. SEPA mandate fields)
#   signer -> a model FK field whose POST value is a tenant id (Mietvertrag GmbH
#             signer, Bescheid CA-side signer). The POST field name == model field.
#             Must have been allowed to sign for the GmbH on the `signed` date.
_TENANT_DOC_FIELDS = {
    "mietvertrag": {"dates": ("renter_signed_at", "company_signed_at"), "signer": "company_signed_by",
                    "signed": "company_signed_at"},
    "sepa_lastschriftmandat": {
        "dates": ("signed_at",),
        "text": ("mandatsreferenz", "kontoinhaber", "bank_name", "iban", "bic"),
    },
    "bescheid_ausbildungsstelle": {"dates": ("signed_at",), "signer": "signed_by", "signed": "signed_at"},
}
_DEFAULT_TENANT_DOC_FIELDS = {"dates": ("signed_at",)}


@login_required
@require_POST
def upload_document(request, pk):
    tenant = get_object_or_404(Tenant, pk=pk)
    caller = _caller(request.user)
    if caller is None or not can_edit(global_roles(request.user), "documents_manage"):
        raise PermissionDenied

    document_type = request.POST.get("document_type", "")
    model = DOCUMENT_MODELS.get(document_type)
    if model is None:
        return HttpResponseBadRequest()
    spec = _TENANT_DOC_FIELDS.get(document_type, _DEFAULT_TENANT_DOC_FIELDS)

    f = request.FILES.get("document_file")
    if not f:
        return HttpResponseBadRequest()
    err = upload_error(f)
    if err:
        messages.error(request, err)
        return redirect("tenant_detail", pk=pk)

    values = {}
    for field in spec["dates"]:
        parsed = _parse_date(request.POST.get(field, ""))
        if parsed is None:
            return HttpResponseBadRequest()
        values[field] = parsed
    for field in spec.get("text", ()):
        val = (request.POST.get(field) or "").strip()
        if not val:
            return HttpResponseBadRequest()
        max_len = model._meta.get_field(field).max_length
        if max_len and len(val) > max_len:
            return HttpResponseBadRequest()
        values[field] = val
    signer_field = spec.get("signer")
    if signer_field:
        raw_signer = request.POST.get(signer_field) or ""
        signer = Tenant.objects.filter(pk=int(raw_signer)).first() if raw_signer.isdigit() else None
        if signer is None:
            return HttpResponseBadRequest()
        if not signatories.may_sign(signer, values[spec["signed"]]):
            messages.error(request, _not_a_signer(signer, values[spec["signed"]]))
            return redirect("tenant_detail", pk=pk)
        values[signer_field] = signer

    # The tenant's own signature isn't modelled here (no co-signers).
    model.objects.create(
        tenant=tenant,
        file_name=f.name,
        file_data=f.read(),
        uploaded_at=now(),
        uploaded_by=caller,
        **values,
    )
    return redirect("tenant_detail", pk=pk)


@login_required
@require_POST
def revoke_document(request, pk, document_type, doc_pk):
    get_object_or_404(Tenant, pk=pk)
    caller = _caller(request.user)
    roles = global_roles(request.user)
    allowed = can_edit(roles, "documents_manage") or (
        document_type == "vertraulichkeitserklaerung" and can_edit(roles, "vertraulichkeitserklaerung_revoke")
    )
    if caller is None or not allowed:
        raise PermissionDenied
    model = DOCUMENT_MODELS.get(document_type)
    if model is None:
        return HttpResponseBadRequest()
    doc = get_object_or_404(model, pk=doc_pk, tenant_id=pk)
    note = (request.POST.get("revoked_note") or "").strip()
    if not note:
        return HttpResponseBadRequest()
    if doc.revoked_at is not None:
        return redirect("tenant_detail", pk=pk)  # already revoked; trigger would reject
    if (
        document_type == "vertraulichkeitserklaerung"
        and clearance.approved_doc_ids([doc.pk])
    ):
        if getattr(request, "impersonator", None):
            raise PermissionDenied
        try:
            others = clearance.revoke(doc.tenant, doc, caller, note)
        except clearance.ClearanceIPAError as exc:
            logger.exception("Clearance revoke failed for tenant %s", pk)
            messages.error(request, gettext("Entzug fehlgeschlagen: %(exc)s") % {"exc": exc})
            return redirect("tenant_detail", pk=pk)
        if others:
            logger.error("Tenant %s still has another approved VE after revoke", pk)
            messages.error(
                request,
                gettext("Es gibt noch eine weitere bestätigte Vertraulichkeitserklärung – "
                        "Gruppe wurde trotzdem entzogen. Bitte prüfen."),
            )
        return redirect("tenant_detail", pk=pk)
    model.objects.filter(pk=doc.pk).update(
        revoked_at=now(), revoked_by_id=caller.pk, revoked_note=note,
    )
    return redirect("tenant_detail", pk=pk)


@login_required
@require_POST
def grant_clearance(request, pk, doc_pk):
    caller = _caller(request.user)
    if caller is None or not clearance.is_granter(request.user):
        raise PermissionDenied
    if getattr(request, "impersonator", None):
        raise PermissionDenied
    doc = get_object_or_404(VertraulichkeitserklaerungDocument, pk=doc_pk, tenant_id=pk)
    tenant = doc.tenant
    # Back to where the granter was (scroll restored by clearance_review.js);
    # the section anchor only when the form sent no position.
    url = reverse("tenant_detail", args=[pk])
    scroll_y, open_state = request.POST.get("scroll_y"), request.POST.get("open_state")
    back = redirect(url if clearance.remember_position(request, pk, scroll_y, open_state=open_state)
                    else url + "#section-documents")
    if doc.revoked_at is not None:
        messages.error(request, gettext("Die Erklärung ist widerrufen."))
        return back
    if not tenant.intranet_username or not tenant.intranet_uuid:
        messages.error(request, gettext("Kein Intranet-Account vorhanden."))
        return back
    if (request.POST.get("confirm_name") or "").strip() != clearance.confirm_name_for(tenant):
        messages.error(request, gettext("Name stimmt nicht überein"))
        return back
    try:
        refuse_on_staging()  # before the passkey: staging has no step-up client
    except FreeIPADisabled as exc:
        messages.error(request, str(exc))
        return back
    if not stepup.is_fresh(request):
        # An unattended open tab must not be enough (CArtei#100): passkey first;
        # back on the page the dialog reopens for the final click.
        clearance.remember_position(request, pk, scroll_y, grant_url=request.path, open_state=open_state)
        return redirect(f"{reverse('stepup_start')}?{urlencode({'next': back.url})}")
    try:
        clearance.grant(tenant, doc, caller)
    except clearance.ClearanceIPAError as exc:
        logger.exception("Clearance grant failed for tenant %s", pk)
        messages.error(request, gettext("Freigabe fehlgeschlagen: %(exc)s") % {"exc": exc})
        return back
    messages.success(request, gettext("Vertraulichkeitsfreigabe erteilt."))
    return back


@login_required
def download_document(request, pk, document_type, doc_pk):
    caller = _caller(request.user)
    model = DOCUMENT_MODELS.get(document_type)
    if model is None:
        return HttpResponseBadRequest()
    if caller is None:
        raise PermissionDenied
    # Per-type read gating (owner + the type's reader roles, e.g. Finanzierung for SEPA).
    roles = set(global_roles(request.user))
    if caller.pk == pk:
        roles.add("owner")
    if not (document_readers(document_type) & roles):
        raise PermissionDenied
    doc = get_object_or_404(model, pk=doc_pk, tenant_id=pk)
    log_file_access(request, "document", type=document_type, tenant=pk, doc=doc.pk)
    return inline_file_response(doc)


def _parse_date(value):
    """ISO date or None on any bad/empty input."""
    try:
        return datetime.date.fromisoformat(value or "")
    except ValueError:
        return None


@login_required
def download_wohnungsgeberbescheinigung(request, assignment_pk, vorgang):
    """Unsigned Wohnungsgeberbescheinigung for the assignment's Einzug or Auszug,
    rendered on demand for the GmbH to sign. The signed copy is not stored: a
    tenant could print a blank one and have it signed again, so it proves
    nothing. For MV/admin and the assignment's own tenant."""
    if vorgang not in wgb.VORGAENGE:
        return HttpResponseBadRequest()
    assignment = get_object_or_404(
        TenantRoomAssignment.objects.select_related("tenant", "room__wg__building"), pk=assignment_pk,
    )
    caller = _caller(request.user)
    if not can_edit(viewer_roles(request.user, assignment.tenant, caller), "wohnungsgeberbescheinigung"):
        raise PermissionDenied
    if vorgang == "auszug" and assignment.moved_out is None:
        messages.error(request, gettext("Ohne Auszugsdatum gibt es keine Auszugsbescheinigung."))
        return redirect("tenant_detail", pk=assignment.tenant_id)
    today = localdate()
    try:
        pdf = wgb.render_pdf(wgb.build_data(assignment, vorgang, today))
    except wgb.NoGeschaeftsfuehrung:
        messages.error(request, gettext(
            "Für heute ist keine Geschäftsführung hinterlegt (Admin → Geschäftsführung)."
        ))
        return redirect("tenant_detail", pk=assignment.tenant_id)
    datum = assignment.moved_in if vorgang == "einzug" else assignment.moved_out
    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = (
        f'attachment; filename="wohnungsgeberbescheinigung-{vorgang}-{datum.isoformat()}.pdf"'
    )
    log_file_access(request, "wohnungsgeberbescheinigung", vorgang=vorgang,
                    assignment=assignment.pk, tenant=assignment.tenant_id)
    response["Cache-Control"] = "private, no-store"
    return response


@login_required
def download_mailbox_list(request):
    """Download the current opted-in Neubau list in the original print format."""
    if not can_edit(global_roles(request.user), "briefkastenliste"):
        raise PermissionDenied
    today = localdate()
    try:
        pdf = generate_mailbox_list(today)
    except NoMailboxResidents:
        messages.info(request, "Aktuell gibt es keine Neubau-Bewohnenden mit Briefkastenlisten-Zustimmung.")
        return redirect("document_list")
    except MailboxListGenerationError as exc:
        logger.exception("Briefkastenliste generation failed")
        messages.error(request, f"Die Briefkastenliste konnte nicht erstellt werden: {exc}")
        return redirect("document_list")

    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="briefkastenliste-{today.isoformat()}.pdf"'
    log_file_access(request, "briefkastenliste")
    response["Cache-Control"] = "private, no-store"
    return response
