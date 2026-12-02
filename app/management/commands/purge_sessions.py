from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.core.management.base import BaseCommand

from app.models import UserSession


class Command(BaseCommand):
    help = (
        "Delete expired Django sessions (clearsessions) and the user_session "
        "metadata rows whose session no longer exists. Runs on every container "
        "start, i.e. at least nightly via cartei-update.timer."
    )

    def handle(self, *args, **options):
        call_command("clearsessions")
        orphans = UserSession.objects.exclude(
            session_key__in=Session.objects.values("session_key")
        ).delete()[0]
        self.stdout.write(f"purged {orphans} orphaned user_session row(s)")
