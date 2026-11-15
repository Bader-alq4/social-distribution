# Remote-node configuration (Phase 2, Step 2)

Remote nodes are stored in `social_remotenode` and managed through Django admin's
**Remote nodes** section. This step adds configuration and credential storage.
Authentication enforcement, connection tests, management REST endpoints, and
network delivery are implemented in later steps; the enabled flags currently
record the administrator's intended connection state.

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
timestamps; deletion removes the node configuration. Network effects of those
actions depend on the authentication and delivery services in later steps.

## Validation

`social.tests.test_remote_nodes` covers canonical URL uniqueness, deployment
prefixes, credential encryption/hashing, missing and incorrect encryption keys,
credential requirements, admin CRUD and password replacement, secret redaction,
and unauthorized management attempts. Migrations and tests use relational scalar
columns; no array or JSON collection fields were introduced.
