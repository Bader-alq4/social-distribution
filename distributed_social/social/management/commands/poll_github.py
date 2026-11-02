"""Run one polling pass; invoke through cron every five minutes."""
import fcntl
import time
from datetime import timedelta

from django.utils import timezone

from django.conf import settings
from django.core.management.base import BaseCommand

from social.github_client import GitHubError
from social.github_sync import eligible_authors, poll_author


class Command(BaseCommand):
    help = 'Publish new public GitHub activity for active local authors.'

    def add_arguments(self, parser):
        parser.add_argument('--author', help='Limit to a local username or full author ID.')
        parser.add_argument('--force', action='store_true',
                            help='Bypass author polling timers and ETags; retain locks and shared rate-limit cooldowns.')
        parser.add_argument('--dry-run', action='store_true', help='Fetch and preview counts without database changes.')

    def handle(self, *args, **options):
        # A process lock is automatically released on exit, including crashes.
        # All cron/manual invocations on this host use the same configured path.
        with open(settings.GITHUB_POLL_LOCK, 'a+') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                self.stdout.write('Another GitHub poll is running; skipped.')
                return
            lock.seek(0)
            try:
                retry_at = float(lock.read() or '0')
            except ValueError:
                retry_at = 0
            if retry_at > time.time():
                self.stdout.write('Shared GitHub rate limit cooldown; skipped.')
                return
            total = 0
            for author in eligible_authors():
                if options['author'] and options['author'] not in (author.username, author.id):
                    continue
                try:
                    count = poll_author(author, dry_run=options['dry_run'], force=options['force'])
                    if count is not None:
                        total += count
                        self.stdout.write(f'{author.username}: {count} new entries')
                except Exception as error:
                    self.stderr.write(f'{author.username}: {error}')
                    if isinstance(error, GitHubError) and error.rate_limited:
                        if not options['dry_run']:
                            retry_at = error.retry_at or (timezone.now() + timedelta(seconds=settings.GITHUB_RETRY_INTERVAL))
                            lock.seek(0)
                            lock.truncate()
                            lock.write(str(retry_at.timestamp()))
                            lock.flush()
                        self.stderr.write('Shared GitHub rate limit reached; stopping this pass.')
                        break
            prefix = 'Would publish' if options['dry_run'] else 'Published'
            self.stdout.write(f'{prefix} {total} GitHub entries.')
