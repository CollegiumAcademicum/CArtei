from datetime import date

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from app.models import GeschaeftsfuehrungMember


def _client(*groups):
    user = User.objects.create_user(username="u", password="pw")
    for name in groups:
        user.groups.add(Group.objects.get_or_create(name=name)[0])
    client = Client()
    client.force_login(user)
    return client


@pytest.mark.django_db
@pytest.mark.parametrize("groups", [(), ("gr.cluster",), ("cartei_mietverwaltung",), ("gr.gmbh",)])
def test_requires_admin_or_gmbh(groups):
    client = _client(*groups)
    assert client.get("/admin/geschaeftsfuehrung/").status_code == 403
    assert client.post("/admin/geschaeftsfuehrung/", {"name": "X", "starts_on": "2025-01-01"}).status_code == 403
    assert not GeschaeftsfuehrungMember.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("group", ["admins", "cartei_gmbh"])
def test_editor_groups_can_add(group):
    client = _client(group)
    assert client.get("/admin/geschaeftsfuehrung/").status_code == 200
    resp = client.post("/admin/geschaeftsfuehrung/", {"name": "Erika Mustermann", "starts_on": "2025-01-01", "ends_on": ""})
    assert resp.status_code == 302
    m = GeschaeftsfuehrungMember.objects.get()
    assert (m.name, m.starts_on, m.ends_on) == ("Erika Mustermann", date(2025, 1, 1), None)


@pytest.mark.django_db
def test_edit_existing():
    m = GeschaeftsfuehrungMember.objects.create(name="Max", starts_on=date(2024, 1, 1))
    client = _client("cartei_gmbh")
    client.post("/admin/geschaeftsfuehrung/", {"pk": m.pk, "name": "Max Muster", "starts_on": "2024-01-01", "ends_on": "2026-02-28"})
    m.refresh_from_db()
    assert (m.name, m.ends_on) == ("Max Muster", date(2026, 2, 28))
    assert GeschaeftsfuehrungMember.objects.count() == 1


@pytest.mark.django_db
def test_end_before_start_rejected():
    client = _client("admins")
    resp = client.post("/admin/geschaeftsfuehrung/", {"name": "X", "starts_on": "2025-06-01", "ends_on": "2025-05-31"})
    assert resp.status_code == 200
    assert "Das Ende darf nicht vor dem Beginn liegen." in resp.content.decode()
    assert not GeschaeftsfuehrungMember.objects.exists()


@pytest.mark.django_db
def test_delete():
    m = GeschaeftsfuehrungMember.objects.create(name="Max", starts_on=date(2024, 1, 1))
    client = _client("cartei_gmbh")
    assert client.get(f"/admin/geschaeftsfuehrung/gf/{m.pk}/delete/").status_code == 405
    assert client.post(f"/admin/geschaeftsfuehrung/gf/{m.pk}/delete/").status_code == 302
    assert not GeschaeftsfuehrungMember.objects.exists()


@pytest.mark.django_db
def test_delete_requires_editor_group():
    m = GeschaeftsfuehrungMember.objects.create(name="Max", starts_on=date(2024, 1, 1))
    assert _client().post(f"/admin/geschaeftsfuehrung/gf/{m.pk}/delete/").status_code == 403
    assert GeschaeftsfuehrungMember.objects.exists()


@pytest.mark.django_db
def test_gmbh_member_admin_tab_leads_to_editor():
    resp = _client("cartei_gmbh").get("/admin/")
    assert resp.status_code == 302
    assert resp.url == "/admin/geschaeftsfuehrung/"


@pytest.mark.django_db
def test_portal_links_editor_for_admins():
    resp = _client("admins").get("/admin/")
    assert resp.status_code == 200
    assert b"/admin/geschaeftsfuehrung/" in resp.content


@pytest.mark.django_db
def test_gmbh_dn_syncs_to_editor_marker(settings):
    from app.auth import sync_user_groups
    settings.CARTEI_GMBH_GROUP = "cn=gf_custom,dc=test"
    user = User.objects.create_user(username="gf", password="pw")
    sync_user_groups(user, {"gf_custom"})
    assert user.groups.filter(name="cartei_gmbh").exists()


def _tenant(first="Erika", last="Mustermann", uid="erika"):
    from app.models import Tenant
    return Tenant.objects.create(first_name=first, last_name=last, email=f"{uid}@example.com",
                                 intranet_username=uid)


@pytest.mark.django_db
def test_gf_member_links_a_person():
    t = _tenant()
    client = _client("cartei_gmbh")
    client.post("/admin/geschaeftsfuehrung/", {"kind": "gf", "name": "Erika M.", "tenant": t.pk,
                                               "starts_on": "2025-01-01", "ends_on": ""})
    assert GeschaeftsfuehrungMember.objects.get().tenant_id == t.pk


@pytest.mark.django_db
def test_zeichnungsberechtigung_add_edit_delete():
    from app.models import Zeichnungsberechtigung
    t = _tenant()
    client = _client("cartei_gmbh")
    client.post("/admin/geschaeftsfuehrung/", {"kind": "zb", "tenant": t.pk, "starts_on": "2026-01-01", "ends_on": ""})
    z = Zeichnungsberechtigung.objects.get()
    assert (z.tenant_id, z.ends_on) == (t.pk, None)
    client.post("/admin/geschaeftsfuehrung/", {"kind": "zb", "pk": z.pk, "tenant": t.pk,
                                               "starts_on": "2026-01-01", "ends_on": "2026-06-30"})
    z.refresh_from_db()
    assert z.ends_on == date(2026, 6, 30)
    html = client.get("/admin/geschaeftsfuehrung/").content.decode()
    assert "Zeichnungsberechtigte" in html and f"/admin/geschaeftsfuehrung/zb/{z.pk}/delete/" in html
    assert client.post(f"/admin/geschaeftsfuehrung/zb/{z.pk}/delete/").status_code == 302
    assert not Zeichnungsberechtigung.objects.exists()


@pytest.mark.django_db
def test_zeichnungsberechtigung_needs_person_and_order():
    from app.models import Zeichnungsberechtigung
    t = _tenant()
    client = _client("admins")
    assert client.post("/admin/geschaeftsfuehrung/", {"kind": "zb", "starts_on": "2026-01-01"}).status_code == 200
    r = client.post("/admin/geschaeftsfuehrung/", {"kind": "zb", "tenant": t.pk,
                                                   "starts_on": "2026-06-01", "ends_on": "2026-05-01"})
    assert "Das Ende darf nicht vor dem Beginn liegen." in r.content.decode()
    assert not Zeichnungsberechtigung.objects.exists()


@pytest.mark.django_db
def test_unknown_kind_rejected():
    client = _client("admins")
    assert client.post("/admin/geschaeftsfuehrung/", {"kind": "x"}).status_code == 400
    assert client.post("/admin/geschaeftsfuehrung/x/1/delete/").status_code == 400


@pytest.mark.django_db
def test_zeichnungsberechtigung_requires_editor_group():
    t = _tenant()
    r = _client("gr.cluster").post("/admin/geschaeftsfuehrung/", {"kind": "zb", "tenant": t.pk, "starts_on": "2026-01-01"})
    assert r.status_code == 403
