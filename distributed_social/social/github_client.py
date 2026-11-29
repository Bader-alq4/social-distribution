"""Public GitHub Events API client. No additional HTTP dependency is needed."""
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings
from django.utils import timezone


class GitHubError(Exception):
    def __init__(self, message, *, retry_at=None, rate_limited=False):
        super().__init__(message)
        self.retry_at = retry_at
        self.rate_limited = rate_limited


@dataclass
class Snapshot:
    events: list
    etag: str
    next_poll_at: datetime
    not_modified: bool = False


def seconds(value, default=0):
    try:
        return max(0, int(value))
    except (ValueError, TypeError):
        return default


class GitHubClient:
    def fetch(self, username, *, etag=''):
        events = []
        response_etag = ''
        delay = settings.GITHUB_POLL_INTERVAL
        for page in range(1, 4):  # GitHub exposes at most 300 events.
            headers = {
                'Accept': 'application/vnd.github+json',
                'User-Agent': 'distributed-social-github-poller',
                'X-GitHub-Api-Version': '2026-03-10',
            }
            if settings.GITHUB_TOKEN:
                headers['Authorization'] = f'Bearer {settings.GITHUB_TOKEN}'
            if page == 1 and etag:
                headers['If-None-Match'] = etag
            request = Request(
                f'https://api.github.com/users/{username}/events/public?per_page=100&page={page}',
                headers=headers,
            )
            try:
                with urlopen(request, timeout=settings.GITHUB_REQUEST_TIMEOUT) as response:
                    delay = max(delay, seconds(response.headers.get('X-Poll-Interval')))
                    if page == 1:
                        response_etag = response.headers.get('ETag', '')
                    data = json.load(response)
                    if not isinstance(data, list) or any(not isinstance(e, dict) for e in data):
                        raise GitHubError('GitHub returned an invalid event list')
                    events.extend(data)
                    if len(data) < 100:
                        break
            except HTTPError as error:
                delay = max(delay, seconds(error.headers.get('X-Poll-Interval')))
                if error.code == 304 and page == 1 and etag:
                    return Snapshot([], etag, timezone.now() + timedelta(seconds=delay), True)
                limited = error.code == 429 or (error.code == 403 and (
                    error.headers.get('X-RateLimit-Remaining') == '0'
                    or error.headers.get('Retry-After') is not None
                ))
                retry = max(delay, settings.GITHUB_RETRY_INTERVAL,
                            seconds(error.headers.get('Retry-After')))
                reset = seconds(error.headers.get('X-RateLimit-Reset'))
                retry_at = timezone.now() + timedelta(seconds=retry)
                if limited and reset:
                    retry_at = max(retry_at, timezone.datetime.fromtimestamp(reset, tz=timezone.get_default_timezone()))
                # Do not log response bodies or request headers (they may contain credentials).
                raise GitHubError(f'GitHub returned HTTP {error.code}', retry_at=retry_at,
                                  rate_limited=limited) from error
            except (URLError, TimeoutError, OSError, ValueError) as error:
                raise GitHubError('GitHub request failed or returned invalid JSON') from error
        return Snapshot(events, response_etag, timezone.now() + timedelta(seconds=delay))
