"""Models with a file column load it lazily (cartei_db#31): list views must not
pull every PDF/photo, only the download view reads the bytes."""
import datetime

import pytest

from app.models import (
    DOCUMENT_MODELS, EnrollmentProof, RoomDamage, WGDamage, WohnungsgeberbescheinigungDocument,
)

BLOB_MODELS = [
    *[(m, "file_data") for m in DOCUMENT_MODELS.values()],
    (WohnungsgeberbescheinigungDocument, "file_data"),
    (EnrollmentProof, "file_data"),
    (RoomDamage, "photo_data"),
    (WGDamage, "photo_data"),
]


@pytest.mark.parametrize("model, blob", BLOB_MODELS, ids=lambda x: getattr(x, "__name__", x))
def test_default_queryset_defers_blob(model, blob):
    sql = str(model.objects.all().query)
    assert f'"{blob}"' not in sql
    assert '"id"' in sql


@pytest.mark.django_db
def test_blob_still_loads_on_access(django_assert_num_queries):
    from app.models import DatenschutzDocument, Tenant
    t = Tenant.objects.create(first_name="L", last_name="T", email="l@t.de",
                              intranet_username="lt_blob", intranet_uuid="00000000-0000-0000-0000-0000000000b1")
    now = datetime.datetime(2026, 12, 2, 9, 0, tzinfo=datetime.timezone.utc)
    DatenschutzDocument.objects.create(tenant=t, file_name="d.pdf", file_data=b"%PDF-x",
                                       signed_at=now.date(), uploaded_at=now, uploaded_by=t)
    with django_assert_num_queries(2):  # row, then the deferred bytes on first access
        doc = DatenschutzDocument.objects.get(tenant=t)
        assert bytes(doc.file_data) == b"%PDF-x"
