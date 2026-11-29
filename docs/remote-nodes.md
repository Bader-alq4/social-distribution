# Remote-node configuration (Phase 2, Step 2)

Remote nodes are stored in `social_remotenode` and managed through Django admin's
**Remote nodes** section. Enabled inbound credentials authenticate peer inbox
requests; outbound credentials authenticate author lookup, delivery, and remote
follow removal. Configure both directions on both nodes for reciprocal federation.
Management is through Django admin.

## Deployment setup

Install the application dependencies and apply migrations:

```sh
venv/bin/python -m pip install -r distributed_social/requirements.txt
venv/bin/python distributed_social/manage.py migrate
```

Generate a Fernet key once:

```sh
venv/bin/python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
```

Store that value as `NODE_CREDENTIAL_KEY` in the deployment's secret environment
configuration, then restart the Django service. Keep the key stable across
restarts and back it up separately from the database. There is no default key
or fallback to `DJANGO_SECRET_KEY`. Existing deployments can migrate without
this variable, but storing or reading outbound passwords requires a valid key.
An absent or malformed key produces a validation error when adding credentials
through admin. A wrong key cannot decrypt previously stored credentials.

Outbound passwords use authenticated encryption through cryptography's
[Fernet implementation](https://cryptography.io/en/stable/fernet/).
Inbound passwords are hashed using Django's configured password hasher.
Changing `NODE_CREDENTIAL_KEY` requires re-entering every outbound password
under the new key; automatic encryption-key rotation is outside this step.

## Adding and editing a peer

1. Log in as a superuser or staff member with the appropriate remote-node model
   permissions. Ordinary authors cannot manage peers.
2. Enter the remote node URL, its outbound username, and its outbound password.
   Outbound sharing is enabled by default; inbound connections are disabled.
3. Save. To configure incoming access, add a unique inbound username and a new
   inbound password, then enable inbound connections. Give those inbound
   credentials to the remote administrator through your normal secure channel.

Credentials are directional: outbound credentials are accepted by the peer;
inbound credentials are issued by this node. They are separate from author
accounts. Entering only outbound credentials does not configure reciprocal
access automatically.

Node root URLs gain `/api/`; existing `/api/` paths retain their deployment
prefix. For example, `https://example.org/social/` and
`https://example.org/social/api/` both normalize to
`https://example.org/social/api/`. Hosts and default ports are normalized,
and canonical API URLs must be unique. Standard `/api/` endpoints are assumed;
arbitrary alternate API path discovery is outside this step.
URLs containing credentials, queries, fragments, or relative path segments are
rejected. HTTP URLs are accepted for local development; this model does not yet
implement outbound destination validation or production transport policy.

Password inputs never show stored values. Leave them blank when editing to
retain existing credentials, or enter a replacement to rotate a password.
Inbound usernames must be unique across peers; unset inbound usernames use SQL
NULL so multiple outbound-only peers can be configured. Usernames cannot contain
colons or control characters, which would make Basic Auth credentials ambiguous.

Each direction has its own enabled flag. Disabling retains the credentials and
timestamps; deletion removes the node configuration. These changes immediately affect
node authentication and outgoing network requests.

## Validation

`social.tests.test_remote_nodes` covers canonical URL uniqueness, deployment
prefixes, credential encryption/hashing, missing and incorrect encryption keys,
credential requirements, admin CRUD and password replacement, secret redaction,
and unauthorized management attempts. Migrations and tests use relational scalar
columns; no array or JSON collection fields were introduced.

## Minimal federation operation

Apply the latest migrations, set `NODE_HOST` to each server's stable public root
URL (including any deployment prefix), and configure reciprocal peers through
admin. `NODE_HOST` determines permanent object IDs; changing it does not migrate
existing accounts. Set `DJANGO_ALLOWED_HOSTS`, disable debug in production, use
HTTPS for Basic credentials, and retain a stable `NODE_CREDENTIAL_KEY`.

Users can follow a remote author's full API ID from their profile and approve
incoming requests on the Follow requests page. Outgoing remote follows retain the
existing optimistic local acceptance behavior; receiving nodes still require
approval before delivering entries. Approval backfills entries, and relationship
removal reconciles entry audiences. Remote entries open locally with working
comment, entry-like, and comment-like forms. Interactions normally go to the
entry owner's inbox; an active remote copy can also accept a relayed interaction.
The owner redistributes its bounded comment/like previews, which are merged
without deleting previously received activities.

Delivery remains synchronous. To recover missed deliveries, run this command
periodically (for example, once per minute through cron or a platform scheduler):

```sh
venv/bin/python distributed_social/manage.py sync_federation
```

It resends current local entries, their images and deletion/revocation notices,
and locally authored interactions on remote entries. It also retries persisted
follow-removal notifications. Disabled or unconfigured peers are not contacted.
This intentionally reuses current state instead of adding a task queue; it is
suitable for small deployments and replays all local entries each pass. Run one
scheduler instance per deployment. Commands do not fetch a global remote feed or
refresh every remote profile.

Entries carry an optional `updated` timestamp. Revocation notices use the existing
DELETED envelope plus `revoked: true`; receiving copies track access per local
inbox and can be granted again. An ordinary DELETED notice is a permanent
tombstone. Peers that do not recognize `revoked` may treat it as permanent deletion;
confirm this extension and node-authenticated relationship DELETE support with
partner implementations. Entry ordering only applies when peers provide updated
timestamps; the command provides convergence for missed deliveries, not a complete
ordered event log. A peer offline for more than an entire bounded activity preview
can miss older interactions; full remote collection backfill is outside this
minimal implementation.
