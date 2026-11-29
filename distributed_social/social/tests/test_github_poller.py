import fcntl
import io
import json
from datetime import timedelta
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from social.github_client import GitHubClient, GitHubError, Snapshot
from social.github_sync import eligible_authors, format_event, poll_author, publish_snapshot
from social.models import Author, Entry, GitHubImportedEvent, GitHubSyncState


class GitHubPollerTests(TestCase):
    def setUp(self):
        self.now = timezone.now()
        self.author = Author.objects.create_user(username='owner', display_name='Owner',
                                                is_active=True, github='https://github.com/owner',
                                                date_joined=self.now - timedelta(hours=1))
        self.client_api = Mock()

    def event(self, event_id='1', kind='PushEvent', **payload):
        return {'id': event_id, 'created_at': self.now.isoformat(), 'public': True,
                'type': kind, 'repo': {'name': 'owner/repo'}, 'payload': payload}

    def snapshot(self, events, etag='tag', not_modified=False):
        return Snapshot(events, etag, self.now + timedelta(minutes=5), not_modified)

    def baseline(self):
        publish_snapshot(self.author, 'owner', self.snapshot([]), polled_at=self.now - timedelta(minutes=1))
        GitHubSyncState.objects.update(next_poll_at=self.now - timedelta(seconds=1))

    def test_complete_flow_public_entry_duplicate_and_deletion(self):
        self.client_api.fetch.return_value = self.snapshot([dict(self.event('old'), created_at=(self.author.date_joined - timedelta(seconds=1)).isoformat())])
        self.assertEqual(poll_author(self.author, client=self.client_api), 0)
        GitHubSyncState.objects.update(next_poll_at=self.now - timedelta(seconds=1),
                                       baseline_at=self.now - timedelta(minutes=1))
        event = self.event('new', ref='refs/heads/main')
        self.client_api.fetch.return_value = self.snapshot([self.event('old'), event])
        self.assertEqual(poll_author(self.author, client=self.client_api), 1)
        entry = Entry.objects.get()
        self.assertEqual(entry.visibility, 'PUBLIC')
        self.assertEqual(entry.published, self.now)
        for route in ('stream_api', 'entry_browse_page'):
            response = self.client.get(reverse(route))
            self.assertIn(entry.id, {item['id'] for item in response.json()['entries']})
        self.assertIn('https://github.com/owner/repo/tree/main', entry.content)
        self.assertContains(self.client.get(reverse('authorprofile', args=[self.author.serial])), entry.title)
        self.assertEqual(publish_snapshot(self.author, 'owner', self.snapshot([event])), 0)
        entry.delete()
        self.assertEqual(publish_snapshot(self.author, 'owner', self.snapshot([event])), 0)
        self.assertEqual(Entry.objects.count(), 0)

    def test_due_interval_and_conditional_request(self):
        self.baseline()
        self.client_api.fetch.return_value = self.snapshot([], not_modified=True)
        self.assertEqual(poll_author(self.author, client=self.client_api), 0)
        self.client_api.fetch.assert_called_once_with('owner', etag='tag')
        self.assertIsNone(poll_author(self.author, client=self.client_api))
        self.assertEqual(self.client_api.fetch.call_count, 1)

    def test_force_bypasses_timer_and_etag_but_keeps_duplicate_protection(self):
        self.baseline()
        GitHubSyncState.objects.update(next_poll_at=self.now + timedelta(hours=1))
        self.client_api.fetch.return_value = self.snapshot([self.event()])
        self.assertIsNone(poll_author(self.author, client=self.client_api))
        self.client_api.fetch.assert_not_called()
        self.assertEqual(poll_author(self.author, client=self.client_api, force=True), 1)
        self.client_api.fetch.assert_called_once_with('owner', etag='')
        self.assertEqual(poll_author(self.author, client=self.client_api, force=True), 0)
        self.assertEqual(Entry.objects.count(), 1)

    def test_dry_run_rolls_back_entries_and_cursors(self):
        self.baseline()
        state = GitHubSyncState.objects.get()
        self.client_api.fetch.return_value = self.snapshot([self.event()], etag='new-tag')
        self.assertEqual(poll_author(self.author, client=self.client_api, dry_run=True), 1)
        self.assertFalse(Entry.objects.exists())
        self.assertFalse(GitHubImportedEvent.objects.exists())
        state.refresh_from_db()
        self.assertEqual(state.etag, 'tag')

    def test_failure_and_partial_invalid_snapshot_preserve_cursor(self):
        self.baseline()
        self.client_api.fetch.side_effect = GitHubError('GitHub unavailable')
        with self.assertRaises(GitHubError):
            poll_author(self.author, client=self.client_api)
        state = GitHubSyncState.objects.get()
        self.assertEqual(state.etag, 'tag')
        self.assertIn('unavailable', state.last_error)
        self.assertGreater(state.next_poll_at, self.now)
        with self.assertRaises(ValueError):
            publish_snapshot(self.author, 'owner', self.snapshot([self.event(), {}]))
        self.assertFalse(Entry.objects.exists())
        self.assertFalse(GitHubImportedEvent.objects.exists())

    def test_entry_failure_rolls_back_cursor_and_deduplication(self):
        self.baseline()
        with patch('social.models.Entry.objects.create', side_effect=RuntimeError('database failure')):
            with self.assertRaises(RuntimeError):
                publish_snapshot(self.author, 'owner', self.snapshot([self.event()], etag='new-tag'))
        self.assertEqual(GitHubSyncState.objects.get().etag, 'tag')
        self.assertFalse(GitHubImportedEvent.objects.exists())

    def test_account_change_in_flight_is_discarded(self):
        self.author.github = 'https://github.com/changed'
        self.author.save()
        self.assertEqual(publish_snapshot(self.author, 'owner', self.snapshot([self.event()])), 0)
        self.assertFalse(GitHubSyncState.objects.exists())

    def test_public_event_backfill_excludes_private_events_and_preserves_deletions(self):
        self.baseline()
        private = dict(self.event('private'), public=False)
        delayed = dict(self.event('delayed'), created_at=(self.now - timedelta(seconds=10)).isoformat())
        star = self.event('star', kind='WatchEvent', action='started')
        GitHubImportedEvent.objects.create(author=self.author, event_id='star')
        snapshot = self.snapshot([private, star, delayed])
        self.assertEqual(publish_snapshot(self.author, 'owner', snapshot), 2)
        entry = GitHubImportedEvent.objects.get(event_id='star').entry
        self.assertIn('WatchEvent', entry.title)
        entry.delete()
        self.assertEqual(publish_snapshot(self.author, 'owner', snapshot), 0)
        self.assertFalse(GitHubImportedEvent.objects.filter(event_id='private').exists())

    def test_supported_formatters_and_missing_fields(self):
        cases = [
            ('PushEvent', {}, 'Pushed'),
            ('PullRequestEvent', {'action': 'opened', 'number': 2}, 'Opened pull request'),
            ('PullRequestEvent', {'action': 'closed', 'pull_request': {'number': 2, 'merged': True}}, 'Merged'),
            ('IssuesEvent', {'action': 'closed', 'issue': {'number': 3, 'title': '<script>x</script>'}}, 'Closed issue'),
            ('CreateEvent', {'ref_type': 'repository'}, 'Created repository'),
            ('ForkEvent', {}, 'Forked'),
            ('ReleaseEvent', {'action': 'published', 'release': {'tag_name': 'v1'}}, 'Published a release'),
        ]
        for kind, payload, expected in cases:
            with self.subTest(kind=kind):
                self.assertIn(expected, format_event(self.event(kind=kind, **payload))['title'])
        self.assertIn('IssuesEvent', format_event(self.event(kind='IssuesEvent', action='opened'))['title'])
        self.assertIsNone(format_event(dict(self.event(), repo=None)))

    def test_command_filter_dry_run_failure_isolation_and_lock(self):
        Author.objects.create_user(username='other', display_name='Other', is_active=True,
                                   github='https://github.com/other')
        with TemporaryDirectory() as directory, override_settings(GITHUB_POLL_LOCK=f'{directory}/poll.lock'):
            with patch('social.management.commands.poll_github.poll_author', return_value=2) as poll:
                call_command('poll_github', author='owner', dry_run=True, force=True, stdout=io.StringIO())
                poll.assert_called_once()
                self.assertEqual(poll.call_args.kwargs, {'dry_run': True, 'force': True})
            with patch('social.management.commands.poll_github.poll_author', side_effect=[GitHubError('offline'), 1]) as poll:
                call_command('poll_github', stdout=io.StringIO(), stderr=io.StringIO())
                self.assertEqual(poll.call_count, 2)
            with open(f'{directory}/poll.lock', 'a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with patch('social.management.commands.poll_github.poll_author') as poll:
                    call_command('poll_github', force=True, stdout=io.StringIO())
                    poll.assert_not_called()

    def test_remote_and_disabled_authors_never_publish(self):
        remote = Author.objects.create_user(
            id='https://remote.example/api/authors/remote', username='remote',
            display_name='Remote', is_active=True, github='https://github.com/remote',
        )
        self.assertEqual(list(eligible_authors()), [self.author])
        self.assertIsNone(poll_author(remote, client=self.client_api))
        self.assertEqual(publish_snapshot(remote, 'remote', self.snapshot([self.event()])), 0)
        self.author.is_active = False
        self.author.save()
        self.assertEqual(publish_snapshot(self.author, 'owner', self.snapshot([self.event()])), 0)
        self.client_api.fetch.assert_not_called()

    def test_new_account_resets_etag_but_imports_since_signup(self):
        self.baseline()
        self.author.github = 'https://github.com/new-owner'
        self.author.save()
        self.client_api.fetch.return_value = self.snapshot([self.event()])
        self.assertEqual(poll_author(self.author, client=self.client_api), 1)
        self.client_api.fetch.assert_called_once_with('new-owner', etag='')
        self.assertEqual(GitHubSyncState.objects.get().github_username, 'new-owner')
        self.assertEqual(Entry.objects.count(), 1)

    def test_old_poll_cutoff_invalidates_etag_without_reimporting_seen_events(self):
        self.baseline()
        GitHubSyncState.objects.update(baseline_at=self.now, etag='old-policy')
        seen = self.event('seen')
        GitHubImportedEvent.objects.create(author=self.author, event_id='seen')
        historical = dict(self.event('historical'), created_at=(self.now - timedelta(minutes=30)).isoformat())
        self.client_api.fetch.return_value = self.snapshot([seen, historical])
        self.assertEqual(poll_author(self.author, client=self.client_api), 1)
        self.client_api.fetch.assert_called_once_with('owner', etag='')
        self.assertEqual(GitHubSyncState.objects.get().baseline_at, self.author.date_joined)
        self.assertEqual(Entry.objects.count(), 1)
        self.assertEqual(publish_snapshot(self.author, 'owner', self.snapshot([seen, historical])), 0)

    def test_shared_rate_limit_is_persisted_across_runs(self):
        error = GitHubError('limited', retry_at=self.now + timedelta(hours=1), rate_limited=True)
        with TemporaryDirectory() as directory, override_settings(GITHUB_POLL_LOCK=f'{directory}/poll.lock'):
            with patch('social.management.commands.poll_github.poll_author', side_effect=error) as poll:
                call_command('poll_github', force=True, stdout=io.StringIO(), stderr=io.StringIO())
                call_command('poll_github', force=True, stdout=io.StringIO(), stderr=io.StringIO())
                self.assertEqual(poll.call_count, 1)


class GitHubClientTests(TestCase):
    def response(self, data, **headers):
        response = io.BytesIO(json.dumps(data).encode())
        response.headers = headers
        return response

    @patch('social.github_client.urlopen')
    def test_pagination_conditional_headers_and_interval(self, urlopen):
        urlopen.side_effect = [self.response([{}] * 100, ETag='new', **{'X-Poll-Interval': '900'}),
                               self.response([{}])]
        before = timezone.now()
        snapshot = GitHubClient().fetch('owner', etag='old')
        self.assertEqual(len(snapshot.events), 101)
        self.assertEqual(snapshot.etag, 'new')
        self.assertGreaterEqual(snapshot.next_poll_at, before + timedelta(seconds=900))
        first = urlopen.call_args_list[0].args[0]
        second = urlopen.call_args_list[1].args[0]
        self.assertEqual(first.get_header('If-none-match'), 'old')
        self.assertIsNone(second.get_header('If-none-match'))
        self.assertIn('page=2', second.full_url)
        self.assertEqual(urlopen.call_args.kwargs['timeout'], 15)

    @patch('social.github_client.urlopen')
    def test_304_and_rate_limit(self, urlopen):
        urlopen.side_effect = HTTPError('url', 304, 'unchanged', {'X-Poll-Interval': '600'}, None)
        self.assertTrue(GitHubClient().fetch('owner', etag='old').not_modified)
        urlopen.side_effect = HTTPError('url', 429, 'limited', {'Retry-After': '3600'}, None)
        with self.assertRaises(GitHubError) as context:
            GitHubClient().fetch('owner')
        self.assertTrue(context.exception.rate_limited)
        self.assertGreater(context.exception.retry_at, timezone.now() + timedelta(minutes=59))

    @patch('social.github_client.urlopen')
    def test_forbidden_with_requests_remaining_does_not_stop_other_authors(self, urlopen):
        urlopen.side_effect = HTTPError('url', 403, 'forbidden', {'X-RateLimit-Remaining': '12'}, None)
        with self.assertRaises(GitHubError) as context:
            GitHubClient().fetch('owner')
        self.assertFalse(context.exception.rate_limited)

    @patch('social.github_client.urlopen')
    def test_network_malformed_and_partial_failure(self, urlopen):
        for failure in [URLError('offline'), self.response({'message': 'invalid'}), self.response([None])]:
            urlopen.side_effect = None
            urlopen.return_value = failure
            if isinstance(failure, Exception):
                urlopen.side_effect = failure
            with self.assertRaises(GitHubError):
                GitHubClient().fetch('owner')
        urlopen.side_effect = [self.response([{}] * 100), URLError('page 2 failed')]
        with self.assertRaises(GitHubError):
            GitHubClient().fetch('owner')
