from datetime import date

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.utils import timezone

from app.auth import rights_group_cns
from app.models import DatenschutzDocument, DocumentType, PhotoerlaubnisDocument, Tenant


def _login(client, username, groups=()):
    Tenant.objects.get_or_create(
        intranet_username=username,
        defaults={"first_name": "PR", "last_name": "Member", "email": f"{username}@ca.de"},
    )
    user = User.objects.create_user(username=username, password="pw")
    for g in groups:
        grp, _ = Group.objects.get_or_create(name=g)
        user.groups.add(grp)
    client.force_login(user)
    return user


def _make_photo_doc(tenant, uploader, *, revoked=False):
    return PhotoerlaubnisDocument.objects.create(
        tenant=tenant,
        file_name="fotoerlaubnis.pdf",
        file_data=b"%PDF-1.4 fake",
        signed_at=date(2025, 1, 1),
        uploaded_at=timezone.now(),
        uploaded_by=uploader,
        revoked_at=timezone.now() if revoked else None,
        revoked_by=uploader if revoked else None,
        revoked_note="widerrufen" if revoked else None,
    )


@pytest.mark.django_db
def test_oeffentlichkeit_group_protected_from_self_join():
    assert "cartei_oeffentlichkeit" in rights_group_cns()


@pytest.mark.django_db
def test_oeffentlichkeit_tenant_list_shows_only_foe_pill():
    uploader = Tenant.objects.create(first_name="MV", last_name="Admin", email="mv@ca.de")
    with_doc = Tenant.objects.create(first_name="Ada", last_name="Yes", email="ada@ca.de")
    revoked_doc = Tenant.objects.create(first_name="Ben", last_name="Rev", email="ben@ca.de")
    no_doc = Tenant.objects.create(first_name="Cora", last_name="No", email="cora@ca.de")

    _make_photo_doc(with_doc, uploader)
    _make_photo_doc(revoked_doc, uploader, revoked=True)
    DatenschutzDocument.objects.create(
        tenant=with_doc, file_name="ds.pdf", file_data=b"%PDF-1.4 ds",
        signed_at=date(2025, 1, 1), uploaded_at=timezone.now(), uploaded_by=uploader,
    )

    c = Client()
    _login(c, "pr_member", groups=["cartei_oeffentlichkeit"])
    resp = c.get("/tenants/?residents=all")
    assert resp.status_code == 200

    rows = {r["tenant"].pk: r for r in resp.context["rows"]}
    assert rows[with_doc.pk]["documents"] == [
        {"short": "FoE", "label": DocumentType.PHOTOERLAUBNIS.label, "present": True}
    ]
    assert rows[with_doc.pk]["documents_missing"] == 0
    assert rows[revoked_doc.pk]["documents"][0]["present"] is False
    assert rows[revoked_doc.pk]["documents_missing"] == 1
    assert rows[no_doc.pk]["documents"][0]["present"] is False


@pytest.mark.django_db
def test_oeffentlichkeit_tenant_detail_and_download_scoped_to_photoerlaubnis():
    uploader = Tenant.objects.create(first_name="MV", last_name="Admin", email="mv@ca.de")
    target = Tenant.objects.create(first_name="Ada", last_name="Yes", email="ada@ca.de")
    foe = _make_photo_doc(target, uploader)
    ds = DatenschutzDocument.objects.create(
        tenant=target, file_name="ds.pdf", file_data=b"%PDF-1.4 ds",
        signed_at=date(2025, 1, 1), uploaded_at=timezone.now(), uploaded_by=uploader,
    )

    c = Client()
    _login(c, "pr_member2", groups=["cartei_oeffentlichkeit"])

    detail = c.get(f"/tenants/{target.pk}/")
    assert detail.status_code == 200
    assert [g["type"] for g in detail.context["document_groups"]] == ["photoerlaubnis"]
    assert detail.context["can_manage_documents"] is False

    # Can list /documents/ with only photoerlaubnis
    doc_list = c.get("/documents/")
    assert doc_list.status_code == 200
    assert {r["type_key"] for r in doc_list.context["rows"]} == {"photoerlaubnis"}

    # Can download Photoerlaubnis PDF
    dl = c.get(f"/tenants/{target.pk}/documents/photoerlaubnis/{foe.pk}/download/")
    assert dl.status_code == 200
    assert dl.content == b"%PDF-1.4 fake"

    # Cannot download other document types
    denied = c.get(f"/tenants/{target.pk}/documents/datenschutz/{ds.pk}/download/")
    assert denied.status_code == 403

    # Cannot revoke photoerlaubnis
    revoke = c.post(
        f"/tenants/{target.pk}/documents/photoerlaubnis/{foe.pk}/revoke/",
        {"revoked_note": "nope"},
    )
    assert revoke.status_code == 403
