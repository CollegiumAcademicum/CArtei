import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect
from django.utils.timezone import now
from django.views.decorators.http import require_POST

from app.access_log import log_file_access
from app.models import EnrollmentProof, EnrollmentType, Tenant
from app.uploads import upload_error
from app.tenant_access import can_edit, global_roles
from app.views._shared import inline_file_response


def _next_semester_end(today=None):
    today = today or datetime.date.today()
    y = today.year
    if today <= datetime.date(y, 3, 31):
        return datetime.date(y, 3, 31)
    if today <= datetime.date(y, 9, 30):
        return datetime.date(y, 9, 30)
    return datetime.date(y + 1, 3, 31)


def _caller(user):
    return Tenant.objects.filter(intranet_username=user.username).first()


@login_required
@require_POST
def upload_proof(request, pk):
    tenant = get_object_or_404(Tenant, pk=pk)
    caller = _caller(request.user)
    if caller is None:
        raise PermissionDenied
    if caller.pk != pk and not _is_mv(request.user):
        raise PermissionDenied

    f = request.FILES.get("proof_file")
    if not f:
        return HttpResponseBadRequest()
    err = upload_error(f)
    if err:
        messages.error(request, err)
        return redirect("tenant_detail", pk=pk)

    enrollment_type = request.POST.get("enrollment_type", "")
    if enrollment_type not in EnrollmentType.values:
        return HttpResponseBadRequest()

    EnrollmentProof.objects.create(
        tenant=tenant,
        enrollment_type=enrollment_type,
        field_of_study=request.POST.get("field_of_study", "") or None,
        educational_institution=request.POST.get("educational_institution", "") or None,
        file_name=f.name,
        file_data=f.read(),
        uploaded_at=now(),
        uploaded_by=caller,
        valid_until=_next_semester_end(),
    )
    return redirect("tenant_detail", pk=pk)


def _is_mv(user):
    """May verify/edit/reject anyone's proofs (Mietverwaltung, admin)."""
    return can_edit(global_roles(user), "enrollment_proofs_verify")


@login_required
@require_POST
def verify_proof(request, pk, proof_pk):
    get_object_or_404(Tenant, pk=pk)
    if not _is_mv(request.user):
        raise PermissionDenied
    caller = _caller(request.user)
    # caller may be None (MV staff without Tenant row); verified_by_id will be NULL
    proof = get_object_or_404(EnrollmentProof, pk=proof_pk, tenant_id=pk)
    enrollment_type = request.POST.get("enrollment_type", proof.enrollment_type)
    if enrollment_type not in EnrollmentType.values:
        enrollment_type = proof.enrollment_type
    try:
        valid_until = datetime.date.fromisoformat(request.POST.get("valid_until", ""))
    except ValueError:
        valid_until = proof.valid_until
    EnrollmentProof.objects.filter(pk=proof.pk).update(
        enrollment_type=enrollment_type,
        field_of_study=request.POST.get("field_of_study", proof.field_of_study) or None,
        educational_institution=request.POST.get("educational_institution", proof.educational_institution) or None,
        valid_until=valid_until,
        verified_at=now(),
        verified_by_id=caller.pk if caller else None,
        needs_human_review=False,
    )
    return redirect("tenant_detail", pk=pk)


@login_required
@require_POST
def revert_proof(request, pk, proof_pk):
    """Clear verification so the vision worker re-analyzes the proof (worker
    picks up rows where verified_at IS NULL AND needs_human_review IS False)."""
    get_object_or_404(Tenant, pk=pk)
    if not _is_mv(request.user):
        raise PermissionDenied
    proof = get_object_or_404(EnrollmentProof, pk=proof_pk, tenant_id=pk)
    EnrollmentProof.objects.filter(pk=proof.pk).update(
        verified_at=None,
        verified_by_id=None,
        needs_human_review=False,
        review_reason=None,
    )
    return redirect("tenant_detail", pk=pk)


@login_required
@require_POST
def reject_proof(request, pk, proof_pk):
    """Reject an unverified proof by deleting it (DB-audited via entity_history
    triggers). No 'rejected' status column exists — the tenant re-uploads."""
    get_object_or_404(Tenant, pk=pk)
    if not _is_mv(request.user):
        raise PermissionDenied
    proof = get_object_or_404(EnrollmentProof, pk=proof_pk, tenant_id=pk)
    if proof.verified_at is not None:
        return HttpResponseBadRequest()
    proof.delete()
    return redirect("tenant_detail", pk=pk)


@login_required
@require_POST
def edit_proof(request, pk, proof_pk):
    get_object_or_404(Tenant, pk=pk)
    caller = _caller(request.user)
    if caller is None:
        raise PermissionDenied
    is_mv = _is_mv(request.user)
    # Allow: the tenant themselves (unverified proofs only), or mietverwaltung/admin
    if caller.pk != pk and not is_mv:
        raise PermissionDenied
    proof = get_object_or_404(EnrollmentProof, pk=proof_pk, tenant_id=pk)
    if proof.verified_at is not None and not is_mv:
        raise PermissionDenied
    enrollment_type = request.POST.get("enrollment_type", proof.enrollment_type)
    if enrollment_type not in EnrollmentType.values:
        return HttpResponseBadRequest()
    EnrollmentProof.objects.filter(pk=proof.pk).update(
        enrollment_type=enrollment_type,
        field_of_study=request.POST.get("field_of_study", proof.field_of_study) or None,
        educational_institution=request.POST.get("educational_institution", proof.educational_institution) or None,
        last_edited_at=now(),
        last_edited_by_id=caller.pk,
    )
    return redirect("tenant_detail", pk=pk)


@login_required
def download_proof(request, pk, proof_pk):
    caller = _caller(request.user)
    if caller is None:
        raise PermissionDenied
    if caller.pk != pk and not _is_mv(request.user):
        raise PermissionDenied
    proof = get_object_or_404(EnrollmentProof, pk=proof_pk, tenant_id=pk)
    log_file_access(request, "enrollment_proof", tenant=pk, doc=proof.pk)
    return inline_file_response(proof)
