import datetime

import pytest
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.utils import timezone

DAY = datetime.timedelta(days=1)


@pytest.mark.django_db
def test_purge_ends_expired_sessions_and_drops_old_history(settings):
    from app.models import UserSession
    settings.SESSION_HISTORY_DAYS = 30
    now = timezone.now()
    Session.objects.create(session_key="live", session_data="", expire_date=now + DAY)
    Session.objects.create(session_key="expired", session_data="", expire_date=now - DAY)
    for key in ("live", "expired", "gone"):  # "gone": Django row already deleted
        UserSession.objects.create(session_key=key, username="u", created_at=now - 2 * DAY)
    UserSession.objects.create(session_key="recent", username="u", created_at=now - 10 * DAY,
                               ended_at=now - 9 * DAY, end_reason="LOGOUT")
    UserSession.objects.create(session_key="old", username="u", created_at=now - 40 * DAY,
                               ended_at=now - 31 * DAY, end_reason="REVOKED")

    call_command("purge_sessions")

    assert set(Session.objects.values_list("session_key", flat=True)) == {"live"}
    rows = {r.session_key: r for r in UserSession.objects.all()}
    assert set(rows) == {"live", "expired", "gone", "recent"}  # "old" is past 30 days
    assert rows["live"].ended_at is None
    assert rows["expired"].end_reason == "EXPIRED"
    assert abs(rows["expired"].ended_at - (now - DAY)) < datetime.timedelta(seconds=1)  # its expiry
    assert rows["gone"].end_reason == "EXPIRED"
    assert rows["recent"].end_reason == "LOGOUT"  # untouched
