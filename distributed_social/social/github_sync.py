import re
from urllib.parse import urlsplit

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import API_PREFIX, AUTHORS_PREFIX, HOST_PREFIX, Author, GitHubImportedEvent, GitHubSyncState


def github_username(url):
    """Accept only HTTPS GitHub profile URLs; normalize usernames for comparison."""
    try:
        parsed = urlsplit(url)
        if (parsed.scheme.lower() != 'https' or parsed.netloc.lower() != 'github.com'
                or parsed.query or parsed.fragment):
            return None
        username = parsed.path.removeprefix('/').removesuffix('/')
        if not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?', username):
            return None
        if '--' in username:
            return None
        return username.lower()
    except ValueError:
        return None


def is_local(author):
    return author.id.startswith(HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX)


def eligible_authors():
    """Local authors are eligible automatically while active and linked."""
    for author in Author.objects.filter(is_active=True, id__startswith=HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX).exclude(github='').iterator():
        if github_username(author.github):
            yield author


@transaction.atomic
def new_activity(author, events, *, polled_at=None, etag='', next_poll_at=None):
    """Record a successful snapshot and return unseen events after the baseline.

    First polls and account changes only establish a baseline. Failed/incomplete
    requests must never call this function. Recheck eligibility against the DB so
    removing a GitHub URL or disabling an author immediately stops processing.
    """
    author = Author.objects.select_for_update().get(pk=author.pk)
    username = github_username(author.github)
    if not is_local(author) or not author.is_active or not username:
        return []

    polled_at = polled_at or timezone.now()
    # Validate before changing state so malformed responses cannot establish a
    # partial baseline or advance polling metadata.
    parsed_events = {}
    if not isinstance(events, list):
        raise ValueError('GitHub snapshot must be a list')
    for event in events:
        if not isinstance(event, dict) or not isinstance(event.get('created_at'), str):
            raise ValueError('GitHub events require an ID and timezone-aware created_at')
        event_id = event.get('id')
        created_at = parse_datetime(event.get('created_at', ''))
        if (not isinstance(event_id, str) or not event_id or len(event_id) > 128
                or created_at is None or timezone.is_naive(created_at)):
            raise ValueError('GitHub events require an ID and timezone-aware created_at')
        parsed_events[event_id] = (event, created_at)

    state, _ = GitHubSyncState.objects.get_or_create(
        author=author, defaults={'github_username': username},
    )
    baseline = state.baseline_at is None or state.github_username != username
    if baseline:
        state.github_username = username
        state.baseline_at = polled_at

    seen = set(GitHubImportedEvent.objects.filter(
        author=author, event_id__in=parsed_events,
    ).values_list('event_id', flat=True))
    candidates = []
    for event_id, (event, created_at) in parsed_events.items():
        if event_id in seen:
            continue
        if baseline or created_at <= state.baseline_at:
            GitHubImportedEvent.objects.get_or_create(author=author, event_id=event_id)
        else:
            candidates.append(event)

    state.etag = etag
    state.last_successful_poll = polled_at
    state.next_poll_at = next_poll_at
    state.last_error = ''
    state.save()
    return sorted(candidates, key=lambda event: parse_datetime(event['created_at']))


def format_event(event):
    """Return safe plain-text entry fields, or None for unsupported/private events."""
    from urllib.parse import quote

    if event.get('public') is not True:
        return None
    repo = event.get('repo') or {}
    payload = event.get('payload') or {}
    if not isinstance(repo, dict) or not isinstance(payload, dict):
        return None
    name = repo.get('name', '')
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', name):
        return None
    url = f'https://github.com/{name}'
    kind = event.get('type')
    action = payload.get('action')
    detail = ''
    if kind == 'PushEvent':
        title = f'Pushed to {name}'
        ref = payload.get('ref')
        if isinstance(ref, str):
            detail = f'Branch: {ref.removeprefix("refs/heads/")}'
            url += '/tree/' + quote(ref.removeprefix('refs/heads/'), safe='')
    elif kind in ('PullRequestEvent', 'IssuesEvent') and action in ('opened', 'closed'):
        is_pr = kind == 'PullRequestEvent'
        item = payload.get('pull_request' if is_pr else 'issue') or {}
        if not isinstance(item, dict):
            return None
        number = item.get('number', payload.get('number'))
        if not isinstance(number, int) or isinstance(number, bool) or number < 1:
            return None
        verb = 'Merged' if is_pr and action == 'closed' and item.get('merged') else action.capitalize()
        title = f'{verb} {"pull request" if is_pr else "issue"} #{number} in {name}'
        detail = item.get('title', '')
        url += f'/{"pull" if is_pr else "issues"}/{number}'
    elif kind == 'CreateEvent' and payload.get('ref_type') == 'repository':
        title = f'Created repository {name}'
    elif kind == 'ForkEvent':
        title = f'Forked {name}'
    elif kind == 'ReleaseEvent' and action == 'published':
        title = f'Published a release in {name}'
        release = payload.get('release') or {}
        if not isinstance(release, dict) or release.get('draft'):
            return None
        detail = release.get('name') or release.get('tag_name', '')
        tag = release.get('tag_name')
        if isinstance(tag, str) and tag:
            url += '/releases/tag/' + quote(tag, safe='')
    else:
        return None
    if not isinstance(detail, str):
        detail = ''
    return {'title': title, 'description': f'Public GitHub activity in {name}',
            'content': '\n\n'.join(part for part in (title, detail, url) if part)}


@transaction.atomic
def publish_snapshot(author, username, snapshot, *, polled_at=None, dry_run=False):
    """Commit entries, deduplication records and the snapshot's cursor together."""
    from .models import ContentType, Entry, VisibilityType

    current = Author.objects.select_for_update().get(pk=author.pk)
    if not is_local(current) or not current.is_active or github_username(current.github) != username:
        return 0  # Profile changed while the HTTP request was in flight.
    state = GitHubSyncState.objects.filter(author=current).first()
    if snapshot.not_modified:
        if state and state.github_username == username and state.baseline_at:
            state.last_successful_poll = polled_at or timezone.now()
            state.next_poll_at = snapshot.next_poll_at
            state.last_error = ''
            state.save()
        count = 0
    else:
        candidates = new_activity(current, snapshot.events, polled_at=polled_at,
                                  etag=snapshot.etag, next_poll_at=snapshot.next_poll_at)
        count = 0
        for event in candidates:
            record, created = GitHubImportedEvent.objects.get_or_create(
                author=current, event_id=event['id'],
            )
            if not created:
                continue
            fields = format_event(event)
            if fields:
                record.entry = Entry.objects.create(
                    author=current.id, contentType=ContentType.PLAIN,
                    visibility=VisibilityType.PUBLIC,
                    published=parse_datetime(event['created_at']), **fields,
                )
                record.save(update_fields=['entry'])
                count += 1
    if dry_run:
        transaction.set_rollback(True)
    return count


def poll_author(author, *, client=None, dry_run=False):
    """Fetch outside database transactions, then atomically publish a snapshot."""
    from datetime import timedelta
    from django.conf import settings
    from .github_client import GitHubClient, GitHubError

    username = github_username(author.github)
    if not is_local(author) or not author.is_active or not username:
        return None
    state = GitHubSyncState.objects.filter(author=author).first()
    same_account = state is not None and state.github_username == username
    if same_account and state.next_poll_at and state.next_poll_at > timezone.now():
        return None
    started_at = timezone.now()
    try:
        snapshot = (client or GitHubClient()).fetch(
            username, etag=state.etag if same_account and state.baseline_at else '',
        )
        return publish_snapshot(author, username, snapshot, polled_at=started_at, dry_run=dry_run)
    except (GitHubError, ValueError, TypeError) as error:
        if not dry_run:
            with transaction.atomic():
                current = Author.objects.select_for_update().get(pk=author.pk)
                if is_local(current) and current.is_active and github_username(current.github) == username:
                    state, _ = GitHubSyncState.objects.get_or_create(
                        author=current, defaults={'github_username': username})
                    if state.github_username != username:
                        state.github_username = username
                        state.baseline_at = None
                        state.etag = ''
                        state.last_successful_poll = None
                    state.last_error = str(error)
                    state.next_poll_at = getattr(error, 'retry_at', None) or (
                        timezone.now() + timedelta(seconds=settings.GITHUB_RETRY_INTERVAL))
                    state.save()
        raise
