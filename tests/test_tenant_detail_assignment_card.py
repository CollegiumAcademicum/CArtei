import datetime
import re

import pytest
from django.contrib.auth.models import Group, User
from django.urls import reverse

from app.models import Building, Room, Tenant, TenantRoomAssignment, WG


@pytest.fixture
def scene(db):
    mv = Tenant.objects.create(
        first_name="MV", last_name="V", email="mv2@example.com",
        intranet_username="mv_tda", intranet_uuid="00000000-0000-0000-0000-000000000301",
    )
    mu = User.objects.create_user(username="mv_tda", password="x")
    mu.groups.add(Group.objects.get_or_create(name="ag.mietverwaltung")[0])
    tenant = Tenant.objects.create(
        first_name="Te", last_name="A", email="te2@example.com",
        intranet_username="te_tda", intranet_uuid="00000000-0000-0000-0000-000000000302",
    )
    b = Building.objects.create(name="NB_TDA")
    w = WG.objects.create(building=b, name="5.03")
    r = Room.objects.create(wg=w, name="5.03.1", size_sqm="11.00")
    a = TenantRoomAssignment.objects.create(
        tenant=tenant, room=r, moved_in=datetime.date(2024, 9, 1)
    )
    return {"tenant": tenant, "assignment": a}


def test_mv_sees_wohnungsgeberbescheinigung_generator_not_upload(client, scene):
    # The signed Wohnungsgeberbescheinigung is no longer stored (a blank one can be
    # printed and signed again); the card only offers the blank form to generate.
    client.login(username="mv_tda", password="x")
    resp = client.get(reverse("tenant_detail", args=[scene["tenant"].pk]))
    body = resp.content.decode()
    pk = scene["assignment"].pk
    assert reverse("wohnungsgeberbescheinigung_download", args=[pk, "einzug"]) in body
    # No end date yet: no Auszug form.
    assert reverse("wohnungsgeberbescheinigung_download", args=[pk, "auszug"]) not in body
    assert f"/assignments/{pk}/documents/upload/" not in body
    assert 'name="document_type" value="wohnungsgeberbescheinigung"' not in body


def test_auszug_generator_appears_once_end_date_is_set(client, scene):
    a = scene["assignment"]
    a.moved_out = datetime.date(2026, 6, 30)
    a.save()
    client.login(username="mv_tda", password="x")
    body = client.get(reverse("tenant_detail", args=[scene["tenant"].pk])).content.decode()
    assert reverse("wohnungsgeberbescheinigung_download", args=[a.pk, "auszug"]) in body


def test_assignment_field_associates_with_per_assignment_form(client, scene):
    # Each card has its own hidden <form id="form-room-{pk}"> for per-assignment
    # save/revert. The edit fields carry form="form-room-{pk}" so they submit with
    # that form instead of wrapping (and thus nesting) other <form>s in the card.
    client.login(username="mv_tda", password="x")
    resp = client.get(reverse("tenant_detail", args=[scene["tenant"].pk]))
    body = resp.content.decode()
    pk = scene["assignment"].pk
    assert f'id="form-room-{pk}"' in body
    # The room <select> for this assignment carries the form-association attr.
    assert re.search(
        rf'name="room_{pk}-room"[^>]*form="form-room-{pk}"'
        rf'|form="form-room-{pk}"[^>]*name="room_{pk}-room"',
        body,
    ), "assignment field is not associated with its per-assignment form"
    # The partial's template comments must not leak into the rendered page
    # (multi-line {# #} comments render as literal text in Django — and a leaked
    # "<form>" in the text suppresses the real per-assignment form in the browser,
    # silently breaking Speichern).
    assert "mode (" not in body
    assert "Needs: assignment" not in body
    assert "Empty by design" not in body
    assert "never nests" not in body
