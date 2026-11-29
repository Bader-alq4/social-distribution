# Automatic GitHub entries

Active authors hosted on this node are automatically polled when their profile
contains `https://github.com/<username>`.

Every poll, including the first, imports unseen events created on or after the
local author's account creation time (`Author.date_joined`). Changing GitHub
usernames keeps that signup cutoff. The last poll time is only polling metadata;
it never determines which activity is new. Events before signup are ignored.
Existing entries are never edited or deleted by the importer, and deleting an
entry does not allow it to be imported again. The first poll after upgrading
refreshes the cached snapshot and can recover previously unsupported events.
Some older records for event types the importer already supported may represent
either skipped events or deleted entries. The importer preserves those records
to avoid recreating deleted entries.

Public events get an entry with the GitHub event timestamp. Pushes, opened/closed
pull requests and issues, repository creations, forks, and published releases
have event-specific text. Other public events use the event type and repository
name. Each entry is plain text and links to GitHub.

## Setup

From the Django project directory, with the virtual environment activated:

```sh
python manage.py migrate
python manage.py poll_github --dry-run
python manage.py poll_github
```

The dry run fetches real public GitHub data and reports entry counts, but rolls
back database changes, including event records and polling state. Limit a pass to one author using
`--author <local-username-or-full-author-ID>`.

For an immediate test fetch, bypass the author's timer and cached ETag:

```sh
python manage.py poll_github --force --author aidan
python manage.py poll_github --force --author aidan --dry-run
```

`--author` is the local username (not the GitHub username). `--force` retains
signup cutoff filtering, event deduplication, overlap locks, and the shared GitHub
rate-limit cooldown.

Optionally set `GITHUB_TOKEN` in the scheduler's environment. Only public endpoints
are queried. Do not place the token in source control or command arguments.
Without authentication GitHub allows only 60 requests per hour shared by the
originating IP; authentication provides a larger request budget.

Install the five-minute cron template in `deploy/github-poll.cron.example` after
replacing its absolute paths. Set the token through your deployment's environment
or a protected environment wrapper; interactive shell exports do not automatically
reach cron. Keep exactly one scheduled poller per deployment. No scheduler is
started by Django's web server, and this repository does not install a machine's
crontab automatically.

On Heroku, configure a recurring `python manage.py poll_github` job in
[Heroku Scheduler](https://devcenter.heroku.com/articles/scheduler) and apply
the database migrations before its first run. The deployment workflow starts
only the web process. Check the scheduler's dyno logs for the poll summary and
errors. Set `NODE_HOST` to the same canonical URL used in local author IDs so
the command can find eligible authors. Heroku Scheduler runs jobs at intervals
of 10 minutes or longer, and its one-off dynos have separate lock files.

## Scheduling and recovery

`GITHUB_POLL_INTERVAL` (300 seconds), `GITHUB_RETRY_INTERVAL` (900 seconds),
`GITHUB_REQUEST_TIMEOUT` (15 seconds), and `GITHUB_POLL_LOCK` are Django settings.
The poller obeys longer `X-Poll-Interval`, `Retry-After`, and rate-reset delays.
It uses ETags on the first page and fetches up to three pages of 100 events. A
failed page discards the entire snapshot without advancing its cursor.

A nonblocking POSIX file lock prevents overlapping command invocations. Its file
also retains a shared rate-limit cooldown across cron runs. The configured lock
path must be writable and persistent on the poller host; do not delete or replace
it during a running pass. Multiple machines need a single dedicated scheduler
host; this file lock is not a distributed lock.

Each author's entries, event records, and successful poll metadata commit in a
single database transaction. Temporary failures record `last_error` and defer
that author. Other authors continue unless the shared GitHub rate limit is reached.
A profile change during a request causes that response to be discarded. Subsequent
scheduled passes retry automatically; individual failures are written to stderr.

Inspect `GitHubSyncState` in the Django shell for `last_error`, `next_poll_at`, and
`last_successful_poll`. Correct invalid/deleted GitHub URLs in the author's profile.
Do not clear import records to retry: those records protect deleted entries from
being recreated. Failed fetches do not advance successful polling metadata.

GitHub exposes at most 300 events from the last 30 days and may delay events by up
to six hours. An outage or sufficiently high activity can therefore cause gaps;
this API cannot provide a complete historical archive.

References:
- https://docs.github.com/en/rest/activity/events
- https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api
