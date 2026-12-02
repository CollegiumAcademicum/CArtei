from datetime import timedelta

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db.models import OuterRef, Subquery
from django.utils import timezone

from app.models import SessionEndReason, UserSession


class Command(BaseCommand):
    help = (
        "End user_session rows whose Django session expired or is gone, delete "
        "expired Django sessions (clearsessions), and drop login history older "
        "than SESSION_HISTORY_DAYS. Runs on every container start, i.e. at least "
        "nightly via cartei-update.timer."
    )

    def handle(self, *args, **options):
        now = timezone.now()
        open_rows = UserSession.objects.filter(ended_at__isnull=True)
        # Before clearsessions deletes them: expired sessions end at their expiry.
        expired = Session.objects.filter(expire_date__lt=now)
        open_rows.filter(session_key__in=expired.values("session_key")).update(
            ended_at=Subquery(expired.filter(session_key=OuterRef("session_key")).values("expire_date")[:1]),
            end_reason=SessionEndReason.EXPIRED,
        )
        # No Django session at all (deleted elsewhere): the end time is unknown, use now.
        open_rows.exclude(session_key__in=Session.objects.values("session_key")).update(
            ended_at=now, end_reason=SessionEndReason.EXPIRED,
        )
        call_command("clearsessions")
        dropped = UserSession.objects.filter(
            ended_at__lt=now - timedelta(days=settings.SESSION_HISTORY_DAYS)
        ).delete()[0]
        self.stdout.write(f"purged {dropped} user_session history row(s)")
