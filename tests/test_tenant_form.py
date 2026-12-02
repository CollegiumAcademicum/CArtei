import pytest


@pytest.mark.django_db
def test_form_trims_to_allowed_fields():
    from app.forms import TenantForm
    form = TenantForm(allowed_fields={"email", "phone"})
    assert set(form.fields) == {"email", "phone"}


@pytest.mark.django_db
def test_form_rejects_bad_email():
    from app.forms import TenantForm
    from app.models import Tenant
    import uuid
    t = Tenant.objects.create(first_name="A", last_name="B", email="a@b.de",
                              intranet_username="ab", intranet_uuid=uuid.uuid4())
    form = TenantForm(data={"email": "not-an-email"}, instance=t, allowed_fields={"email"})
    assert not form.is_valid()
    assert "email" in form.errors


@pytest.mark.django_db
def test_form_saves_allowed_field():
    from app.forms import TenantForm
    from app.models import Tenant
    import uuid
    t = Tenant.objects.create(first_name="A", last_name="B", email="a@b.de",
                              intranet_username="cd", intranet_uuid=uuid.uuid4())
    form = TenantForm(data={"email": "new@b.de"}, instance=t, allowed_fields={"email"})
    assert form.is_valid(), form.errors
    form.save()
    t.refresh_from_db()
    assert t.email == "new@b.de"


def _room(name="R1"):
    from app.models import Building, WG, Room
    b = Building.objects.create(name="B" + name)
    wg = WG.objects.create(building=b, name="WG" + name, cluster="OG1")
    return Room.objects.create(wg=wg, name=name, size_sqm=14)


def _tenant(u):
    from app.models import Tenant
    import uuid
    return Tenant.objects.create(first_name=u, last_name="X", email=f"{u}@b.de",
                                 intranet_username=u, intranet_uuid=uuid.uuid4())


def _post(room, source):
    return {"new_room-room": room.pk, "new_room-moved_in": "2024-01-01",
            "new_room-is_sublet": "on", "new_room-sublet_of_tenant": source.pk}


@pytest.mark.django_db
def test_sublet_source_must_rent_the_room():
    import datetime
    from app.forms import TenantRoomAssignmentForm
    from app.models import TenantRoomAssignment
    room, other = _room("A"), _tenant("landlord")
    # Landlord rents the room -> allowed.
    TenantRoomAssignment.objects.create(tenant=other, room=room, moved_in=datetime.date(2024, 1, 1))
    assert TenantRoomAssignmentForm(data=_post(room, other), prefix="new_room").is_valid()


@pytest.mark.django_db
def test_sublet_source_who_does_not_rent_is_rejected():
    from app.forms import TenantRoomAssignmentForm
    room, stranger = _room("B"), _tenant("stranger")
    form = TenantRoomAssignmentForm(data=_post(room, stranger), prefix="new_room")
    assert not form.is_valid()
    assert "sublet_of_tenant" in form.errors


@pytest.mark.django_db
def test_sublet_source_whose_tenancy_ended_is_rejected():
    import datetime
    from app.forms import TenantRoomAssignmentForm
    from app.models import TenantRoomAssignment
    room, former = _room("C"), _tenant("former")
    TenantRoomAssignment.objects.create(tenant=former, room=room,
        moved_in=datetime.date(2020, 1, 1), moved_out=datetime.date(2021, 1, 1))
    assert not TenantRoomAssignmentForm(data=_post(room, former), prefix="new_room").is_valid()


@pytest.mark.django_db
@pytest.mark.parametrize("target_email", ["other@b.de", "OTHER@b.de"])
def test_form_rejects_duplicate_email_case_insensitive(target_email):
    from unittest.mock import patch
    from app.forms import TenantForm
    t1 = _tenant("t1")
    t1.email = "other@b.de"
    t1.save()
    t2 = _tenant("t2")
    form = TenantForm(data={"email": target_email}, instance=t2, allowed_fields={"email"})
    assert not form.is_valid()
    assert "email" in form.errors
    assert "Diese E-Mail-Adresse wird bereits verwendet." in form.errors["email"]


@pytest.mark.django_db
def test_form_allows_same_tenant_own_email():
    from app.forms import TenantForm
    t1 = _tenant("t1")
    form = TenantForm(data={"email": t1.email.upper()}, instance=t1, allowed_fields={"email"})
    assert form.is_valid(), form.errors


@pytest.mark.django_db
def test_form_rejects_ldap_taken_email():
    from unittest.mock import patch
    from app.forms import TenantForm
    t = _tenant("t_ldap")
    with patch("app.ldap_utils.is_ldap_mail_taken", return_value=True):
        form = TenantForm(data={"email": "ldap_taken@b.de"}, instance=t, allowed_fields={"email"})
        assert not form.is_valid()
        assert "email" in form.errors
        assert "Diese E-Mail-Adresse wird bereits im Intranet verwendet." in form.errors["email"]


@pytest.mark.django_db
def test_locale_blank_option_is_dash():
    from app.forms import TenantForm
    form = TenantForm(allowed_fields={"locale"})
    assert form.fields["locale"].choices == [("", "—"), ("de", "Deutsch"), ("en", "English")]


def _base(room, **extra):
    return {"new_room-room": room.pk, "new_room-moved_in": "2024-01-10",
            **{f"new_room-{k}": v for k, v in extra.items()}}


@pytest.mark.django_db
@pytest.mark.parametrize("extra, field", [
    ({"moved_out": "2024-01-09"}, "moved_out"),
    ({"key_received": "2024-01-10", "key_returned": "2024-01-09"}, "key_returned"),
    ({"mailbox_key_received": "2024-01-10", "mailbox_key_returned": "2024-01-09"}, "mailbox_key_returned"),
])
def test_assignment_date_order_is_a_field_error(extra, field):
    # Mirrors the cartei_db CHECK constraints; without it the save would 500.
    from app.forms import TenantRoomAssignmentForm
    form = TenantRoomAssignmentForm(data=_base(_room("D"), **extra), prefix="new_room")
    assert not form.is_valid()
    assert field in form.errors


@pytest.mark.django_db
def test_assignment_same_day_dates_are_valid():
    from app.forms import TenantRoomAssignmentForm
    form = TenantRoomAssignmentForm(data=_base(
        _room("E"), moved_out="2024-01-10", key_received="2024-01-10", key_returned="2024-01-10",
    ), prefix="new_room")
    assert form.is_valid(), form.errors


@pytest.mark.django_db
def test_sublet_source_requires_is_sublet():
    import datetime
    from app.forms import TenantRoomAssignmentForm
    from app.models import TenantRoomAssignment
    room, landlord = _room("F"), _tenant("landlord_f")
    TenantRoomAssignment.objects.create(tenant=landlord, room=room, moved_in=datetime.date(2024, 1, 1))
    form = TenantRoomAssignmentForm(data=_base(room, sublet_of_tenant=landlord.pk), prefix="new_room")
    assert not form.is_valid()
    assert "sublet_of_tenant" in form.errors


@pytest.mark.django_db
def test_no_sublet_from_self_on_tenant_page():
    import datetime
    from app.forms import TenantRoomAssignmentForm
    from app.models import TenantRoomAssignment
    room, me = _room("G"), _tenant("me_g")
    TenantRoomAssignment.objects.create(tenant=me, room=room, moved_in=datetime.date(2024, 1, 1))
    form = TenantRoomAssignmentForm(data=_post(room, me), prefix="new_room", tenant=me)
    assert not form.is_valid()
    assert "sublet_of_tenant" in form.errors


@pytest.mark.django_db
def test_no_sublet_from_self_on_wg_page():
    import datetime
    from app.forms import RoomAssignmentCreateForm
    from app.models import TenantRoomAssignment
    room, me = _room("H"), _tenant("me_h")
    TenantRoomAssignment.objects.create(tenant=me, room=room, moved_in=datetime.date(2024, 1, 1))
    form = RoomAssignmentCreateForm(data={
        "new-tenant": me.pk, "new-moved_in": "2024-02-01",
        "new-is_sublet": "on", "new-sublet_of_tenant": me.pk,
    }, prefix="new", room=room)
    assert not form.is_valid()
    assert "sublet_of_tenant" in form.errors
