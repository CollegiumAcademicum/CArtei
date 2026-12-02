import datetime

import pytest

from app.models import (
    DatenschutzDocument, PhotoerlaubnisDocument, Tenant,
)


@pytest.fixture
def tenant(db):
    return Tenant.objects.create(
        first_name="Lea", last_name="Test", email="lea@example.com",
        intranet_username="ltest_docm", intranet_uuid="00000000-0000-0000-0000-000000000001",
    )


@pytest.mark.parametrize("model", [DatenschutzDocument, PhotoerlaubnisDocument])
def test_document_roundtrip(db, tenant, model):
    doc = model.objects.create(
        tenant=tenant, file_name="d.pdf", file_data=b"x",
        signed_at=datetime.date(2026, 8, 1),
        uploaded_at=datetime.datetime(2026, 8, 2, 9, 0, tzinfo=datetime.timezone.utc),
        uploaded_by=tenant,
    )
    assert model.objects.get(pk=doc.pk).file_name == "d.pdf"


def test_tenant_has_no_consent_date_fields():
    field_names = {f.name for f in Tenant._meta.get_fields()}
    assert "data_priv_signed_at" not in field_names
    assert "photo_allowance_signed_at" not in field_names
