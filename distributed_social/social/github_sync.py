import re
from urllib.parse import urlsplit

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import Author, GitHubImportedEvent, GitHubSyncState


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


def eligible_authors():
    """Local Author records are eligible automatically while active and linked."""
    for author in Author.objects.filter(is_active=True).exclude(github='').iterator():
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
    if not author.is_active or not username:
        return []

    polled_at = polled_at or timezone.now()
    # Validate before changing state so malformed responses cannot establish a
    # partial baseline or advance polling metadata.
    parsed_events = {}
    for event in events:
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
