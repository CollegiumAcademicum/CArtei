import datetime

import pytest
from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from app import signatories
from app.models import (
    Building, GmbhGeschaeftsfuehrungMember, MietvertragDocument, Room, Tenant, TenantRoomAssignment, WG,
    WohnungsgeberbescheinigungDocument, GmbhZeichnungsberechtigung,
)

D = datetime.date


def _t(uid):
    return Tenant.objects.create(first_name=uid.title(), last_name="Test", email=f"{uid}@example.com",
                                 intranet_username=uid)


@pytest.fixture
def people(db):
    gf, zb, nobody = _t("gf"), _t("zb"), _t("nobody")
    GmbhGeschaeftsfuehrungMember.objects.create(tenant=gf, starts_on=D(2025, 1, 1), ends_on=D(2025, 12, 31))
    GmbhZeichnungsberechtigung.objects.create(tenant=zb, starts_on=D(2026, 3, 1))
    return {"gf": gf, "zb": zb, "nobody": nobody}


@pytest.mark.parametrize("who,day,ok", [
    ("gf", D(2025, 1, 1), True), ("gf", D(2025, 12, 31), True),   # term boundaries inclusive
    ("gf", D(2024, 12, 31), False), ("gf", D(2026, 1, 1), False),
    ("zb", D(2026, 3, 1), True), ("zb", D(2030, 1, 1), True),       # open-ended
    ("zb", D(2026, 2, 28), False),
    ("nobody", D(2025, 6, 1), False),
])
def test_may_sign(people, who, day, ok):
    assert signatories.may_sign(people[who], day) is ok


def test_signer_choices_only_people_with_a_term(people):
    assert [t.intranet_username for t in signatories.signer_choices()] == ["gf", "zb"]


@pytest.fixture
def mv_client(client, people):
    mv = _t("mv_sig")
    u = User.objects.create_user(username="mv_sig", password="x")
    u.groups.add(Group.objects.get_or_create(name="ag.mietverwaltung")[0])
    client.force_login(u)
    return client


def _pdf():
    return SimpleUploadedFile("d.pdf", b"%PDF-1.4 d", content_type="application/pdf")


@pytest.mark.parametrize("signer,signed,stored", [
    ("gf", "2025-06-01", True), ("gf", "2026-06-01", False), ("nobody", "2025-06-01", False),
])
def test_mietvertrag_signer_checked_on_company_signing_date(mv_client, people, signer, signed, stored):
    owner = people["nobody"]
    r = mv_client.post(reverse("document_upload", args=[owner.pk]), {
        "document_type": "mietvertrag", "renter_signed_at": "2025-05-01",
        "company_signed_at": signed, "company_signed_by": people[signer].pk, "document_file": _pdf(),
    }, follow=True)
    assert MietvertragDocument.objects.exists() is stored
    if not stored:
        assert "nicht für die GmbH unterschreiben" in r.content.decode()


def test_bescheid_signer_checked(mv_client, people):
    from app.models import BescheidAusbildungsstelleDocument
    post = lambda by, day: mv_client.post(reverse("document_upload", args=[people["nobody"].pk]), {
        "document_type": "bescheid_ausbildungsstelle", "signed_at": day, "signed_by": people[by].pk,
        "document_file": _pdf()})
    post("nobody", "2026-04-01")
    assert not BescheidAusbildungsstelleDocument.objects.exists()
    post("zb", "2026-04-01")
    assert BescheidAusbildungsstelleDocument.objects.count() == 1


def test_wohnungsgeberbescheinigung_signer_checked(mv_client, people):
    b = Building.objects.create(name="NB_SIG", street="S 1", postal_code="69126", city="Heidelberg")
    r = Room.objects.create(wg=WG.objects.create(building=b, name="1.01"), name="1.01.1", size_sqm="10.00")
    a = TenantRoomAssignment.objects.create(tenant=people["nobody"], room=r, moved_in=D(2026, 1, 1))
    post = lambda day: mv_client.post(reverse("assignment_document_upload", args=[a.pk]), {
        "document_type": "wohnungsgeberbescheinigung", "signed_at": day,
        "company_signed_by": people["zb"].pk, "document_file": _pdf()})
    post("2026-01-15")  # before the GmbhZeichnungsberechtigung starts
    assert not WohnungsgeberbescheinigungDocument.objects.exists()
    post("2026-03-15")
    assert WohnungsgeberbescheinigungDocument.objects.count() == 1


def test_dropdown_lists_only_signers(mv_client, people):
    html = mv_client.get(reverse("tenant_detail", args=[people["nobody"].pk])).content.decode()
    select = html[html.index('name="company_signed_by"'):]
    select = select[:select.index("</select>")]
    assert f'value="{people["gf"].pk}"' in select and f'value="{people["zb"].pk}"' in select
    assert f'value="{people["nobody"].pk}"' not in select


def test_empty_signer_list_explains_itself(mv_client, people):
    GmbhGeschaeftsfuehrungMember.objects.all().delete()
    GmbhZeichnungsberechtigung.objects.all().delete()
    html = mv_client.get(reverse("tenant_detail", args=[people["nobody"].pk])).content.decode()
    assert "Niemand darf für die GmbH unterschreiben" in html


def test_signer_choices_carry_terms(people):
    GmbhZeichnungsberechtigung.objects.create(tenant=people["gf"], starts_on=D(2027, 1, 1))
    terms = {t.intranet_username: t.signing_terms for t in signatories.signer_choices()}
    assert terms == {"gf": "2025-01-01..2025-12-31 2027-01-01..", "zb": "2026-03-01.."}


def test_dropdown_options_carry_terms_for_client_check(mv_client, people):
    html = mv_client.get(reverse("tenant_detail", args=[people["nobody"].pk])).content.decode()
    select = html[html.index('name="company_signed_by"'):]
    select = select[:select.index("</select>")]
    assert 'data-signer-date="company_signed_at"' in select
    assert f'value="{people["gf"].pk}" data-terms="2025-01-01..2025-12-31"' in select
