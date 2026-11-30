import datetime

import pytest
from django.contrib.auth.models import Group, User
from django.urls import reverse

from app.document_generation import wohnungsgeberbescheinigung as wgb
from app.models import Building, GmbhGeschaeftsfuehrungMember, Room, Tenant, TenantRoomAssignment, WG

D = datetime.date


@pytest.fixture
def setup(db):
    mv = User.objects.create_user(username="mv_wgb", password="x")
    mv.groups.add(Group.objects.get_or_create(name="ag.mietverwaltung")[0])
    tenant = Tenant.objects.create(
        first_name="Erika", last_name="Mustermann", preferred_name="Eri", email="e@example.com",
        phone="123", profile_setup_completed_at=datetime.datetime.now(datetime.timezone.utc),
        intranet_username="ten_wgb", intranet_uuid="00000000-0000-0000-0000-000000000301",
    )
    User.objects.create_user(username="ten_wgb", password="x")
    Tenant.objects.create(
        first_name="Oth", last_name="Er", email="o@example.com",
        phone="123", profile_setup_completed_at=datetime.datetime.now(datetime.timezone.utc),
        intranet_username="oth_wgb", intranet_uuid="00000000-0000-0000-0000-000000000302",
    )
    User.objects.create_user(username="oth_wgb", password="x")
    b = Building.objects.create(name="NB_WGB", street="Musterstraße 1", postal_code="69126", city="Heidelberg")
    r = Room.objects.create(wg=WG.objects.create(building=b, name="2.09"), name="2.09.3", size_sqm="11.00")
    a = TenantRoomAssignment.objects.create(tenant=tenant, room=r, moved_in=D(2026, 7, 1))
    def gf(first, last, **term):
        t = Tenant.objects.create(first_name=first, last_name=last, email=f"{first}@gf.example",
                                  intranet_username=f"gf_{first.lower()}")
        GmbhGeschaeftsfuehrungMember.objects.create(tenant=t, **term)
    gf("Alt", "Ausgeschieden", starts_on=D(2020, 1, 1), ends_on=D(2025, 12, 31))
    gf("Zoe", "Später", starts_on=D(2024, 1, 1))
    gf("Anna", "Früher", starts_on=D(2023, 1, 1))
    gf("Noch", "Nicht", starts_on=D(2027, 1, 1))
    return {"assignment": a}


def test_build_data_einzug(setup):
    data = wgb.build_data(setup["assignment"], "einzug", D(2026, 7, 3))
    assert data == {
        "vorgang": "einzug", "datum": "01.07.2026",
        "anschrift": ["Musterstraße 1", "69126 Heidelberg"], "wohnung": "2.09",
        "personen": ["Erika Mustermann"],  # legal name, not preferred_name
        "ort_datum": "Heidelberg, 03.07.2026",
        "geschaeftsfuehrung": ["Anna Früher", "Zoe Später"],  # in office on the generation date
    }


def test_build_data_auszug_uses_moved_out(setup):
    a = setup["assignment"]
    a.moved_out = D(2027, 9, 30)
    assert wgb.build_data(a, "auszug", D(2027, 10, 2))["datum"] == "30.09.2027"


def test_build_data_refuses_without_geschaeftsfuehrung(setup):
    with pytest.raises(wgb.NoGeschaeftsfuehrung):
        wgb.build_data(setup["assignment"], "einzug", D(2019, 1, 1))


def _url(setup, vorgang):
    return reverse("wohnungsgeberbescheinigung_download", args=[setup["assignment"].pk, vorgang])


def test_mv_downloads_einzug_pdf(client, setup):
    client.login(username="mv_wgb", password="x")
    resp = client.get(_url(setup, "einzug"))
    assert resp.status_code == 200
    assert resp.content.startswith(b"%PDF")
    assert resp["Content-Disposition"] == 'attachment; filename="wohnungsgeberbescheinigung-einzug-2026-07-01.pdf"'


def test_own_tenant_downloads(client, setup):
    client.login(username="ten_wgb", password="x")
    resp = client.get(_url(setup, "einzug"))
    assert resp.status_code == 200 and resp.content.startswith(b"%PDF")


def test_other_tenant_cannot_download(client, setup):
    client.login(username="oth_wgb", password="x")
    assert client.get(_url(setup, "einzug")).status_code == 403


def test_auszug_needs_moved_out(client, setup):
    client.login(username="mv_wgb", password="x")
    resp = client.get(_url(setup, "auszug"))
    assert resp.status_code == 302
    TenantRoomAssignment.objects.filter(pk=setup["assignment"].pk).update(moved_out=D(2027, 9, 30))
    assert client.get(_url(setup, "auszug")).status_code == 200


def test_unknown_vorgang_rejected(client, setup):
    client.login(username="mv_wgb", password="x")
    assert client.get(_url(setup, "umzug")).status_code == 400


def test_no_geschaeftsfuehrung_redirects_with_message(client, setup):
    GmbhGeschaeftsfuehrungMember.objects.all().delete()
    client.login(username="mv_wgb", password="x")
    resp = client.get(_url(setup, "einzug"), follow=True)
    assert "keine Geschäftsführung hinterlegt" in resp.content.decode()


@pytest.mark.parametrize("username", ["mv_wgb", "ten_wgb"])
def test_card_links_for_mv_and_own_tenant(client, setup, username):
    page = reverse("tenant_detail", args=[setup["assignment"].tenant_id])
    client.login(username=username, password="x")
    html = client.get(page).content.decode()
    assert _url(setup, "einzug") in html and _url(setup, "auszug") not in html
