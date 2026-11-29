# API documentation

Run the Django application and open **[/api/docs/](http://localhost:8000/api/docs/)**
for Swagger UI. The machine-readable OpenAPI 3.0.3 document is available at
**[/api/schema/](http://localhost:8000/api/schema/)**. Both are public and require
no additional Python dependencies or migrations. Swagger UI's pinned JavaScript
and CSS assets load from jsDelivr, so viewing the interactive UI requires internet
access; the JSON schema is served entirely by Django.

Swagger documents every `/api/` business route and its supported methods,
including legacy compatibility endpoints and the form-based profile API.
HTML pages, Django admin, login, signup, and logout are outside the JSON contract.
Operations describe authentication, ownership, pagination, visibility, request
fields, response formats, errors, and whether a response is empty or redirects.

## Trying requests

1. Use **Authorize → basicAuth** with a local account's username and password.
   Accounts must be approved and active. For federation inbox delivery, use the
   inbound credentials of an enabled remote node configured by an administrator.
2. Alternatively, log in at `/login/`, then open or reload Swagger UI. The browser
   sends the session cookie and Swagger adds `X-CSRFToken` to same-origin writes.
   Do not manually enter a session cookie in Authorize. The profile form endpoint
   only accepts session authentication.
3. Expand an operation, select **Try it out**, fill in the path/query parameters
   and body, and select **Execute**. These are real requests: write operations
   change data and may deliver activities to remote nodes.

Basic node authentication establishes the sending node's identity; it does not
make the node a local author or grant profile/entry/follow ownership. Only the
inbox accepts node-delivered `entry`, `follow`, `comment`, and `like` activities.
Comments and likes normally go to the entry owner's inbox, including likes on
comments. An active recipient copy may also accept a relayed interaction; the
entry owner redistributes updated entry previews to the permitted audience.
Node-authenticated DELETE requests may remove follow relationships involving
that node's own authors, but cannot change unrelated relationships.

## Identifiers and paths

A **serial** is the final segment of a local resource's URL ID. For an author ID
`http://localhost:8000/api/authors/alice`, the author serial is `alice`.
An **FQID** is the entire URL ID, including scheme and host. Use the full URL for
FQID parameters, not just a serial. When constructing URLs manually, percent-encode
FQIDs as a path value, for example with Python's `urllib.parse.quote(fqid, safe='')`.
Swagger UI encodes path parameter values for requests.

Preserve trailing slashes exactly as shown. In particular,
`/api/authors/{author_serial}/entries/{entry_serial}/likes` is the paginated public
collection API, while the route ending in `/likes/` is an authenticated legacy
API with a fixed first page. The two routes intentionally have different contracts.

## Entry visibility and pagination

Direct entry/image/collection reads allow PUBLIC and UNLISTED entries, owners,
mutual friends for FRIENDS entries, and staff. Hidden, missing, and deleted entries
return 404. List feeds have stricter rules: anonymous users see PUBLIC entries;
authenticated users additionally see their own entries, followed authors' UNLISTED
entries, and mutual friends' FRIENDS entries. Staff can see all non-deleted entries
in author lists, but the stream uses ordinary user visibility.

Entry list responses use `{"entries": [...]}`; author listings use
`{"type": "authors", "authors": [...]}`. Comment/like collections use `src`,
`count`, `page_number`, and `size`. Embedded entry previews contain at most five
comments and fifty likes; fetch their collection URLs to retrieve further pages.
Legacy comment listings return a bare array. Page/size validation and limits vary
by endpoint and are recorded on each operation in Swagger.

Create and replace entry bodies use camelCase field names and require `title`,
`contentType`, `content`, and `visibility`. PNG/JPEG content is base64 text without
a data URL prefix; image endpoints return decoded binary bytes. Use DELETE for
local entry deletion, which marks the entry DELETED and synchronizes remote copies.
Only remote inbox deletion notices accept `visibility: DELETED` in JSON.

An optional `revoked: true` on a DELETED notice removes access for the receiving
inbox without permanently deleting the shared cached entry. Ordinary DELETED
notices retain permanent tombstones, including when the entry was not previously
received. Later valid deliveries may restore revoked access. The optional
`updated` timestamp orders entry content versions when supplied by the origin.

Example creation with a local account (curl prompts for the password):

```sh
curl --user alice \
  --header 'Content-Type: application/json' \
  --data '{"title":"Hello","contentType":"text/plain","content":"Hello from Goldenrod","visibility":"PUBLIC"}' \
  http://localhost:8000/api/authors/alice/entries/
```

## Maintaining the contract

Edit `social/api_docs.py` alongside API behavior changes. It defines shared schemas
and per-method operations explicitly because these function views return several
different envelopes and content types. Add or change paths using the exact URL
pattern, document error statuses and ownership restrictions, and update examples.

From the repository root, run:

```sh
venv/bin/python distributed_social/manage.py test social.tests.test_api_docs
```

The tests enforce coverage of every business API route and HTTP method, unique
operation IDs, resolvable schema references, path parameters, public documentation
access, and CSRF cookie initialization. They do not replace behavioral API tests.

Swagger UI integration follows the upstream
[installation](https://swagger.io/docs/open-source-tools/swagger-ui/usage/installation/)
and [configuration](https://swagger.io/docs/open-source-tools/swagger-ui/usage/configuration/)
guides. The online validator is disabled and authorization is not persisted.
