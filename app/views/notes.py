from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect
from django.utils.timezone import now
from django.views.decorators.http import require_POST

from app.models import InternalNote, NoteSubjectType, Tenant, TenantRoomAssignment, WG
from app.tenant_access import can_edit, global_roles
from app.views._shared import redirect_next

# Note thread (source_group) -> its tenant_access item: who may write/delete it.
# "belegung" is the shared thread on room assignments (Mietverwaltung + Belegium).
_SOURCE_GROUP_ITEMS = {
    "mietverwaltung": "notes_mietverwaltung",
    "belegung": "room_assignment_notes",
    "clustersprechende": "cluster_notes",
}

# Permitted subject types per thread + target model to validate existence.
_SOURCE_GROUP_SUBJECTS = {
    "mietverwaltung": frozenset({NoteSubjectType.TENANT}),
    "belegung": frozenset({NoteSubjectType.ROOM_ASSIGNMENT}),
    "clustersprechende": frozenset({NoteSubjectType.TENANT, NoteSubjectType.CLUSTER, NoteSubjectType.WG}),
}
_SUBJECT_MODELS = {
    NoteSubjectType.TENANT: Tenant,
    NoteSubjectType.ROOM_ASSIGNMENT: TenantRoomAssignment,
    NoteSubjectType.WG: WG,
}
_MAX_INT32 = 2**31 - 1


def _user_source_groups(user):
    """Return list of source_group values the user may write/delete."""
    roles = global_roles(user)
    return sorted(g for g, item in _SOURCE_GROUP_ITEMS.items() if can_edit(roles, item))


def _author(user):
    return Tenant.objects.filter(intranet_username=user.username).first()


@login_required
@require_POST
def add_note(request):
    source_group = request.POST.get("source_group", "")
    subject_type = request.POST.get("subject_type", "")
    raw_subject_id = request.POST.get("subject_id", "").strip()
    body = request.POST.get("body", "").strip()

    if subject_type not in NoteSubjectType.values:
        raise PermissionDenied

    allowed = _user_source_groups(request.user)
    if source_group not in allowed or not body or not raw_subject_id:
        raise PermissionDenied

    if subject_type not in _SOURCE_GROUP_SUBJECTS.get(source_group, frozenset()):
        return HttpResponseBadRequest()
    if not raw_subject_id.isdigit():
        return HttpResponseBadRequest()
    subject_id = int(raw_subject_id)
    if subject_id <= 0 or subject_id > _MAX_INT32:
        return HttpResponseBadRequest()

    target_model = _SUBJECT_MODELS.get(subject_type)
    if target_model is not None:
        get_object_or_404(target_model, pk=subject_id)

    author = _author(request.user)
    if author is None:
        raise PermissionDenied

    InternalNote.objects.create(
        body=body,
        source_group=source_group,
        subject_type=subject_type,
        subject_id=subject_id,
        created_at=now(),
        created_by=author,
    )
    return redirect_next(request)


@login_required
@require_POST
def delete_note(request, pk):
    note = get_object_or_404(InternalNote, pk=pk)

    allowed = _user_source_groups(request.user)
    if note.source_group not in allowed:
        raise PermissionDenied

    author = _author(request.user)
    if author is None:
        raise PermissionDenied
    InternalNote.objects.filter(pk=note.pk, deleted_at__isnull=True).update(
        deleted_at=now(), deleted_by=author,
    )
    return redirect_next(request)
