"""Regression tests for all security-audit fixes across CArtei."""
import datetime
import uuid
from decimal import Decimal
from unittest.mock import Mock, patch

import pytest
from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from app import ldap_utils, stepup
from app.middleware import IMPERSONATED_USER_SESSION_KEY, IMPERSONATION_GROUP
from app.models import (
    AGAbfrage, AGAbfrageHealth, AGAbfrageResult, Building,
    EnrollmentProof, EnrollmentType, Room, RoomDamage, RoomDamageLine,
    Tenant, TenantRoomAssignment, Uebergabe, WG,
)
from app.uploads import upload_error

pytestmark = pytest.mark.django_db


def _user(username, *groups):
    u = User.objects.create_user(username=username, password="pw")
    for g in groups:
        u.groups.add(Group.objects.get_or_create(name=g)[0])
    return u


def _tenant(username, first="Echter", last="Name", preferred="Spitzname"):
    return Tenant.objects.create(
        first_name=first, last_name=last, preferred_name=preferred,
        email=f"{username}@example.com", intranet_username=username,
        intranet_uuid=uuid.uuid4(),
    )


def _room():
    b = Building.objects.create(name=f"B-{uuid.uuid4().hex[:6]}", street="S", postal_code="69126", city="HD")
    wg = WG.objects.create(building=b, name="1.01")
    return Room.objects.create(wg=wg, name="1.01.1", size_sqm=Decimal("15.00"))


def test_impersonation_excludes_admins_and_granters(client):
    imp = _user("imp_user", IMPERSONATION_GROUP)
    adm = _user("adm_target_user", "admins")
    gr = _user("gr_target_user", "cartei_grant_clearance")
    res = _user("res_target_user")
    client.force_login(imp)

    body = client.get(reverse("impersonation_choose")).content.decode()
    assert "res_target_user" in body
    assert "adm_target_user" not in body
    assert "gr_target_user" not in body
    assert client.post(reverse("impersonation_start", args=[adm.pk])).status_code == 404
    assert client.post(reverse("impersonation_start", args=[gr.pk])).status_code == 404

    # Even a forged session value targeting an admin is cleared by middleware.
    s = client.session
    s[IMPERSONATED_USER_SESSION_KEY] = adm.pk
    s.save()
    assert client.get(reverse("admin_portal")).status_code == 403
    assert IMPERSONATED_USER_SESSION_KEY not in client.session


def test_impersonation_clears_stepup_and_blocks_stepup_endpoints(client):
    imp = _user("imp", IMPERSONATION_GROUP)
    res = _user("res")
    client.force_login(imp)
    s = client.session
    s[stepup.SESSION_KEY] = 1234567890
    s.save()
    client.post(reverse("impersonation_start", args=[res.pk]))
    assert stepup.SESSION_KEY not in client.session
    assert client.get(reverse("stepup_start")).status_code == 403
    assert client.get(reverse("stepup_callback")).status_code == 403


def test_stepup_rejects_missing_uuids(client, monkeypatch):
    # Tenant with intranet_uuid=None must never match claim with ipaUniqueID=None.
    Tenant.objects.create(first_name="No", last_name="Uuid", email="nu@example.com",
                          intranet_username="nouuid", intranet_uuid=None)
    client.force_login(_user("nouuid"))
    client.get(reverse("stepup_start"))
    state = client.session[stepup._FLOW_KEY]["state"]
    monkeypatch.setattr("app.stepup.requests.post", lambda *a, **k: Mock(ok=True, json=lambda: {"id_token": "t"}))
    monkeypatch.setattr("app.auth.KeycloakOIDCBackend.verify_token", lambda self, tok, nonce: {
        "aud": "cartei-stepup", "iss": "https://kc.test/realms/test",
        "auth_time": 1700000000, "ipaUniqueID": None,
    })
    client.get(reverse("stepup_callback"), {"state": state, "code": "c"})
    assert stepup.SESSION_KEY not in client.session


def test_room_card_save_preserves_deposit_amount_and_blocks_belegium_iban(client):
    room = _room()
    t = _tenant("res1")
    today = datetime.date.today()
    a = TenantRoomAssignment.objects.create(
        tenant=t, room=room, moved_in=today,
        deposit_iban="DE89370400440532013000", deposit_amount=Decimal("900.00"),
    )

    # MV saves room card without deposit_amount in POST -> deposit_amount stays 900.00!
    mv = _user("mv", "ag.mietverwaltung")
    client.force_login(mv)
    resp = client.post(reverse("tenant_detail", args=[t.pk]), {
        "section": "housing",
        "assignment_ids": [str(a.pk)],
        f"room_{a.pk}-room": str(room.pk),
        f"room_{a.pk}-moved_in": today.isoformat(),
        f"room_{a.pk}-deposit_iban": "DE89370400440532013000",
    })
    assert resp.status_code == 302
    a.refresh_from_db()
    assert a.deposit_amount == Decimal("900.00")

    # Belegium cannot see or alter deposit_iban, nor backdate moved_in outside 14d window.
    bel = _user("bel", "gr.belegium")
    client.force_login(bel)
    html = client.get(reverse("tenant_detail", args=[t.pk])).content.decode()
    assert "DE89370400440532013000" not in html
    resp = client.post(reverse("tenant_detail", args=[t.pk]), {
        "section": "housing",
        "assignment_ids": [str(a.pk)],
        f"room_{a.pk}-room": str(room.pk),
        f"room_{a.pk}-moved_in": (today - datetime.timedelta(days=30)).isoformat(),
        f"room_{a.pk}-deposit_iban": "DE00ATTACKERIBAN",
        f"room_{a.pk}-deposit_amount": "0.00",
    })
    assert resp.status_code == 200  # rejected due to moved_in backdating
    a.refresh_from_db()
    assert a.moved_in == today
    assert a.deposit_iban == "DE89370400440532013000"
    assert a.deposit_amount == Decimal("900.00")


def test_legal_names_not_leaked_to_public_users(client):
    t = _tenant("echter_name", first="Geheimvorname", last="Geheimnachname", preferred="Spitzi")
    viewer = _user("viewer")
    _tenant("viewer", first="Viewer", last="One", preferred="Viewy")
    client.force_login(viewer)

    list_html = client.get(reverse("tenant_list") + "?residents=all").content.decode()
    assert "Spitzi" in list_html
    assert "geheimnachname" not in list_html.lower()
    assert "geheimvorname" not in list_html.lower()

    detail_html = client.get(reverse("tenant_detail", args=[t.pk])).content.decode()
    assert "Spitzi" in detail_html
    assert "echter_name" not in detail_html
    assert "Geheimnachname" not in detail_html


def test_owner_cannot_edit_verified_proof_and_mv_cannot_reject_verified_proof(client):
    t = _tenant("stu")
    u = _user("stu")
    mv = _user("mv", "ag.mietverwaltung")
    proof = EnrollmentProof.objects.create(
        tenant=t, enrollment_type=EnrollmentType.STUDY, file_name="p.pdf", file_data=b"%PDF",
        uploaded_at=timezone.now(), valid_until=datetime.date(2027, 3, 31),
        verified_at=timezone.now(),
    )
    client.force_login(u)
    resp = client.post(reverse("enrollment_proof_edit", args=[t.pk, proof.pk]), {
        "enrollment_type": EnrollmentType.APPRENTICESHIP,
    })
    assert resp.status_code == 403
    proof.refresh_from_db()
    assert proof.enrollment_type == EnrollmentType.STUDY

    client.force_login(mv)
    resp = client.post(reverse("enrollment_proof_reject", args=[t.pk, proof.pk]))
    assert resp.status_code == 400
    assert EnrollmentProof.objects.filter(pk=proof.pk).exists()


def test_completed_handover_rejects_new_damages(client):
    room = _room()
    author = _tenant("mv_h")
    mv = _user("mv_h", "ag.mietverwaltung")
    u = Uebergabe.objects.create(
        room=room, conducted_by=author, conducted_at=timezone.now(),
        completed_at=timezone.now(),
    )
    client.force_login(mv)
    assert client.get(reverse("uebergabe_step", args=[u.pk])).status_code == 302
    resp = client.post(reverse("uebergabe_damage", args=[u.pk]) + "?step=0", {
        "line": RoomDamageLine.values[0], "note": "late damage",
    })
    assert resp.status_code == 403
    assert not RoomDamage.objects.exists()


def test_abfragen_rejects_invalid_group_prefix_and_invalid_status_health(client, monkeypatch):
    t = _tenant("agmem")
    u = _user("agmem", "ag.garten", "cartei_werkstatt")
    today = datetime.date.today()
    ab = AGAbfrage.objects.create(
        date=today, ends_at=today + datetime.timedelta(days=5),
        grace_ends_at=today + datetime.timedelta(days=10),
    )
    monkeypatch.setattr(ldap_utils, "get_ag_members", lambda cn: [])
    client.force_login(u)

    # Marker group outside ag./gr./in. must be rejected.
    assert client.get(reverse("ag_edit", args=[ab.pk, "cartei_werkstatt"])).status_code == 403

    # Bogus status/health and non-digit status_<pk> are ignored cleanly (no 500, no persist).
    resp = client.post(reverse("ag_edit", args=[ab.pk, "ag.garten"]), {
        f"status_{t.pk}": "BOGUS_STATUS",
        "status_notanint": "AKTIV",
        "health": "BOGUS_HEALTH",
    })
    assert resp.status_code == 302
    assert not AGAbfrageResult.objects.exists()
    assert not AGAbfrageHealth.objects.exists()


def test_upload_pairs_extension_with_magic_bytes():
    png_as_pdf = SimpleUploadedFile("fake.pdf", b"\x89PNG\r\n\x1a\n" + b"\x00" * 20)
    assert upload_error(png_as_pdf) is not None
    pdf_as_jpg = SimpleUploadedFile("fake.jpg", b"%PDF-1.7\n")
    assert upload_error(pdf_as_jpg) is not None
    real_pdf = SimpleUploadedFile("ok.pdf", b"%PDF-1.7\n")
    assert upload_error(real_pdf) is None


def test_ldap_dn_escaping_and_group_guard():
    seen = []

    class FakeConn:
        def search_s(self, base, scope, flt, attrs):
            seen.append(flt)
            return []

    with patch.object(ldap_utils, "_connect", return_value=FakeConn()):
        ldap_utils.get_ag_members("ag.x,cn=admins)(uid=*")
    # Comma, equals, and parens must be both DN-escaped and filter-escaped.
    assert "cn=ag.x\\5c,cn\\5c=admins\\29\\28uid\\5c=\\2a" in seen[0]

    with pytest.raises(ldap_utils.GroupIPAError):
        ldap_utils.add_group_member("confidentiality_clearance", "alice")
    with pytest.raises(ldap_utils.GroupIPAError):
        ldap_utils.remove_group_member("gr.cluster", "alice")


def test_gunicorn_access_logger_escapes_logfmt_and_redacts_tokens():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "gunicorn_conf", Path(__file__).resolve().parents[1] / "gunicorn.conf.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert '\\"' in mod._safe_logfmt('Mozilla" event=file_access\nfake=1')
    assert "\n" not in mod._safe_logfmt('Mozilla\nfake=1')
    assert mod._TOKEN_RE.sub("_", "/admin/sessions/abcdefghijklmnopqrstuvwxyz123456/revoke/") == "/admin/sessions/_/revoke/"
