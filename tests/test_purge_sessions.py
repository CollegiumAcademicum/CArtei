import datetime

import pytest
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.utils import timezone


@pytest.mark.django_db
def test_purge_drops_expired_sessions_and_their_metadata():
    from app.models import UserSession
    now = timezone.now()
    Session.objects.create(session_key="live", session_data="", expire_date=now + datetime.timedelta(hours=1))
    Session.objects.create(session_key="expired", session_data="", expire_date=now - datetime.timedelta(hours=1))
    for key in ("live", "expired", "gone"):  # "gone": Django row already deleted
        UserSession.objects.create(session_key=key, username="u", created_at=now)

    call_command("purge_sessions")

    assert set(Session.objects.values_list("session_key", flat=True)) == {"live"}
    assert set(UserSession.objects.values_list("session_key", flat=True)) == {"live"}
