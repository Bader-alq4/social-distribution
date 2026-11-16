"""Replay current state using idempotent inbox deliveries; suitable for cron."""
from django.core.management.base import BaseCommand

from social.activity_federation import deliver_activity, parent_entry
from social.entry_federation import sync_edited_entry, notify_relationship_removal
from social.models import Comment, Entry, HOST_PREFIX, Like, PendingFollowRemoval
from social.visibility import is_local


class Command(BaseCommand):
    help = 'Resend local entries and interactions to configured peers, including missed deliveries.'

    def handle(self, *args, **options):
        prefix = HOST_PREFIX + 'api/authors/'
        entries = 0
        activities = 0
        failed = 0
        for pending in PendingFollowRemoval.objects.all().iterator():
            notify_relationship_removal(pending.remote_author, pending.collection, pending.local_author)
        for entry in Entry.objects.filter(author__startswith=prefix).iterator():
            sync_edited_entry(entry)
            entries += 1
        for model in (Comment, Like):
            for activity in model.objects.filter(author__startswith=prefix).iterator():
                try:
                    if is_local(parent_entry(activity).author):
                        continue  # Local entries were redistributed above.
                    if deliver_activity(activity):
                        activities += 1
                    else:
                        failed += 1
                except Entry.DoesNotExist:
                    continue
        self.stdout.write(f'Synchronized {entries} entries; delivered {activities} interactions; {failed} interactions not delivered.')
