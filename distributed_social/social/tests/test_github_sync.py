from datetime import timedelta

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from social.github_sync import eligible_authors, github_username, new_activity
from social.models import Author, Entry, GitHubImportedEvent, GitHubSyncState


class GitHubSyncTests(TestCase):
    def setUp(self):
        self.author = Author.objects.create_user(
            username='owner', display_name='Owner', is_active=True,
            github='https://github.com/Owner',
        )
        self.now = timezone.now()

    def event(self, event_id, seconds=0):
        return {'id': event_id, 'created_at': (self.now + timedelta(seconds=seconds)).isoformat()}

    def test_eligibility_and_url_validation(self):
        self.assertEqual(list(eligible_authors()), [self.author])
        self.assertEqual(github_username('https://github.com/Owner/'), 'owner')
        for url in ['', 'http://github.com/owner', 'https://evil.com/owner',
                    'https://github.com/owner/repo', 'https://github.com/owner?x=1',
                    'https://github.com/a--b']:
            self.assertIsNone(github_username(url))
        self.author.is_active = False
        self.author.save()
        self.assertEqual(list(eligible_authors()), [])
        self.assertEqual(new_activity(self.author, [], polled_at=self.now), [])
        self.assertFalse(GitHubSyncState.objects.exists())

    def test_baseline_and_only_new_activity(self):
        old = self.event('old', -60)
        self.assertEqual(new_activity(self.author, [old], polled_at=self.now), [])
        fresh = self.event('fresh', 60)
        delayed_old = self.event('delayed-old', -30)
        self.assertEqual(new_activity(self.author, [old, fresh, delayed_old, fresh]), [fresh])
        self.assertEqual(Entry.objects.count(), 0)
        # Future publisher records an event only when its entry is committed.
        GitHubImportedEvent.objects.create(author=self.author, event_id='fresh')
        self.assertEqual(new_activity(self.author, [fresh]), [])
        self.assertTrue(GitHubImportedEvent.objects.filter(event_id='delayed-old').exists())

    def test_empty_first_poll_still_establishes_baseline(self):
        new_activity(self.author, [], polled_at=self.now)
        self.assertEqual(new_activity(self.author, [self.event('new', 1)]), [self.event('new', 1)])

    def test_changed_account_gets_fresh_baseline(self):
        new_activity(self.author, [], polled_at=self.now)
        self.author.github = 'https://github.com/another'
        self.author.save()
        later = self.now + timedelta(minutes=5)
        self.assertEqual(new_activity(self.author, [self.event('existing', 60)], polled_at=later), [])
        state = GitHubSyncState.objects.get(author=self.author)
        self.assertEqual(state.github_username, 'another')
        self.assertEqual(state.baseline_at, later)

    def test_removed_url_stops_processing(self):
        self.author.github = ''
        self.author.save()
        self.assertEqual(list(eligible_authors()), [])
        self.assertEqual(new_activity(self.author, [], polled_at=self.now), [])
        self.assertFalse(GitHubSyncState.objects.exists())

    def test_invalid_snapshot_does_not_set_baseline(self):
        with self.assertRaises(ValueError):
            new_activity(self.author, [self.event('valid'), {'id': 'invalid'}])
        self.assertFalse(GitHubSyncState.objects.exists())
        self.assertFalse(GitHubImportedEvent.objects.exists())

    def test_deleted_entry_keeps_deduplication_record(self):
        new_activity(self.author, [], polled_at=self.now)
        entry = Entry.objects.create(author=self.author.id, title='GitHub', content='activity', contentType='text/plain')
        record = GitHubImportedEvent.objects.create(author=self.author, event_id='new', entry=entry)
        entry.delete()
        record.refresh_from_db()
        self.assertIsNone(record.entry)
        self.assertEqual(new_activity(self.author, [self.event('new', 60)]), [])
        with self.assertRaises(IntegrityError), transaction.atomic():
            GitHubImportedEvent.objects.create(author=self.author, event_id='new')
