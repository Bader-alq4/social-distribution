# Follows API

Following authors, approving or denying follow requests, and seeing followers, following and friends.
Code: `social/follows.py`, follow views in `social/views.py`. Tests: `social/tests/test_following.py`.

## Conventions

- `AUTHOR_SERIAL`: the last part of a local author's id, e.g. `111`.
- `FOREIGN_AUTHOR_FQID`: another author's full id, **percent-encoded** (`:` becomes `%3A`, `/` becomes `%2F`). For example, the id `http://localhost:8000/api/authors/222` is written as `http%3A%2F%2Flocalhost%3A8000%2Fapi%2Fauthors%2F222`.
- You must be logged in (`403` otherwise) and can only use your own `AUTHOR_SERIAL` (`403` otherwise). The exception is `GET .../followers/{FOREIGN_AUTHOR_FQID}/`, which any logged-in caller may use.
- A trailing `/` is required. Unlisted methods return `405`. An unknown `AUTHOR_SERIAL` returns `404`.
- No endpoint is paginated: lists return everything.
- A follow counts only once it's approved. Pending requests appear only in `follow_requests`.

## Objects

**Author object**

```json
{
    "type": "author",
    "id": "http://localhost:8000/api/authors/111",
    "host": "http://localhost:8000/api/",
    "displayName": "Greg Johnson",
    "web": "http://localhost:8000/authors/111",
    "github": "http://github.com/gjohnson",
    "profileImage": "https://i.imgur.com/k7XVwpB.jpeg"
}
```

| Field | Type | Purpose |
|---|---|---|
| `type` | string | Always `"author"` |
| `id` | URL | The author's unique full id; use it as `FOREIGN_AUTHOR_FQID` |
| `host` | URL | API root of the author's node |
| `displayName` | string | Name to show in the UI |
| `web` | URL | The author's HTML profile page |
| `github` | URL | GitHub profile, or `""` |
| `profileImage` | URL | Avatar image, or `""` |

**Follow request object**

```json
{
    "type": "follow",
    "summary": "Greg Johnson wants to follow Lara Croft",
    "actor": {author object},
    "object": {author object}
}
```

| Field | Type | Purpose |
|---|---|---|
| `type` | string | Always `"follow"` |
| `summary` | string | Human-readable text for the UI |
| `actor` | author object | Who wants to follow |
| `object` | author object | Who is being followed |

## Endpoints

None of these take a request body.

### `/api/authors/{AUTHOR_SERIAL}/following/`

**GET**: list the authors you follow. Use it to show your "Following" list; to check one author, use the detail endpoint below instead.
Response `200`: `{"type": "following", "following": [list of author objects]}`

- Example: `GET /api/authors/111/following/` -> `{"type": "following", "following": [{author object for Lara}]}`
- Example: following nobody -> `{"type": "following", "following": []}`

### `/api/authors/{AUTHOR_SERIAL}/following/{FOREIGN_AUTHOR_FQID}/`

**GET**: check whether you follow an author, e.g. to choose between a Follow and an Unfollow button. `200` with their author object, or `404` if not (including while your request is pending).

- Example: Greg follows Lara -> `200` `{author object for Lara}`
- Example: Greg's request is still pending -> `404`

**PUT**: send a follow request; the other author must approve it. (To approve someone following *you*, use PUT on `followers`.) `201` with a follow request object if new; `200` if it already existed, so repeating is safe; `400` if you try to follow yourself; `404` `{"detail": "No such author."}` if the author doesn't exist.

- Example: `PUT /api/authors/111/following/http%3A%2F%2Flocalhost%3A8000%2Fapi%2Fauthors%2F222/` -> `201` `{follow request object}`
- Example: Greg follows himself -> `400` `{"detail": "Authors can't follow themselves"}`

**DELETE**: unfollow, or cancel a pending request. If you were friends, you no longer are. `204`, or `404` if there was nothing to remove.

- Example: Greg unfollows Lara -> `204`
- Example: the same request again -> `404`

### `/api/authors/{AUTHOR_SERIAL}/followers/`

**GET**: list the authors who follow you. Pending requests aren't included; see `follow_requests`.
Response `200`: `{"type": "followers", "followers": [list of author objects]}`

- Example: `GET /api/authors/222/followers/` -> `{"type": "followers", "followers": [{author object for Greg}]}`
- Example: no followers -> `{"type": "followers", "followers": []}`

### `/api/authors/{AUTHOR_SERIAL}/followers/{FOREIGN_AUTHOR_FQID}/`

**GET**: check whether an author follows you. Any logged-in caller may use this (the spec marks it `[local, remote]`), so a requester can see whether they were accepted. `200` with their author object, or `404` if not (including pending).

- Example: `GET /api/authors/222/followers/http%3A%2F%2Flocalhost%3A8000%2Fapi%2Fauthors%2F111/` -> `200` `{author object for Greg}`
- Example: Greg doesn't follow Lara -> `404`

**PUT**: approve a follow request. `200` with the new follower's author object, or `404` if there was no request.

- Example: Lara approves Greg -> `200` `{author object for Greg}`
- Example: approving someone who never asked -> `404`

**DELETE**: deny a request, or remove an existing follower. `204`, or `404` if there was nothing to remove.

- Example: Lara denies Greg -> `204`
- Example: the same request again -> `404`

### `/api/authors/{AUTHOR_SERIAL}/follow_requests/`

**GET**: list the requests waiting for your approval. Approve or deny each with PUT or DELETE on `followers`.
Response `200`: `{"type": "follow_requests", "follow_requests": [list of follow request objects]}`. The spec doesn't define this shape, so other nodes may differ.

- Example: `GET /api/authors/222/follow_requests/` -> `{"type": "follow_requests", "follow_requests": [{follow request object: Greg -> Lara}]}`
- Example: no requests -> `{"type": "follow_requests", "follow_requests": []}`

## User story examples

Greg's serial is `111`, Lara's is `222`. `{greg}` and `{lara}` stand for their percent-encoded ids.

| Story | API calls |
|---|---|
| #32 Follow a local author | `PUT /api/authors/111/following/{lara}/` -> `201` |
| #34 Know about follow requests | `GET /api/authors/222/follow_requests/` -> Greg's request is listed |
| #33 Approve or deny | Approve: `PUT /api/authors/222/followers/{greg}/` -> `200`. Deny: `DELETE` on the same URL -> `204` |
| #35 Unfollow | `DELETE /api/authors/111/following/{lara}/` -> `204` |
| #38 Know followers and following | `GET /api/authors/222/followers/` and `GET /api/authors/111/following/` -> `200` lists |
| #36 Friends | Both `GET /api/authors/111/following/{lara}/` and `GET /api/authors/222/following/{greg}/` return `200`. There's no friends endpoint; code uses `follows.are_friends(a, b)`, e.g. for friends-only entries |
| #37 Unfriend | Greg unfollows Lara (#35). Then `GET /api/authors/111/following/{lara}/` -> `404`, so they're no longer friends, while `GET /api/authors/222/following/{greg}/` -> `200`, so Lara still follows Greg |


# Entries API

### POST — Create Entry

**Endpoint:** `POST /api/authors/{AUTHOR_SERIAL}/entries/`

**Purpose:** Creates a new entry for a local author. Use POST to create an entry; use PUT instead to edit an existing entry.

**Authentication:** Required. Authors can only create entries under their own accounts. `AUTHOR_SERIAL` is the last part of the author's ID.

**Request fields:**

| Field | Type | Required | Description |
|---|---|---|---|
| `title` | string | Yes | Entry title |
| `description` | string | No | Optional description |
| `contentType` | string | Yes | `text/plain`, `text/markdown`, `image/png;base64`, `image/jpeg;base64`, or `application/base64` |
| `content` | string | Yes | Text, CommonMark, or base64-encoded image data; cannot be empty |
| `visibility` | string | Yes | `PUBLIC`, `UNLISTED`, or `FRIENDS` |

**Example 1 — Create a plain-text entry**

Request: `POST /api/authors/abc123/entries/`

```json
{
  "title": "My First Post",
  "description": "Introduction",
  "contentType": "text/plain",
  "content": "Hello everyone!",
  "visibility": "PUBLIC"
}
```

**Response:** `201 Created`

```json
{
  "id": "http://localhost:8000/api/authors/abc123/entries/post456",
  "author": {
    "type": "author",
    "id": "http://localhost:8000/api/authors/abc123",
    "host": "http://localhost:8000/api/",
    "displayName": "Jack",
    "web": "http://localhost:8000/authors/abc123",
    "github": "",
    "profileImage": ""
  },
  "contentType": "text/plain",
  "content": "Hello everyone!",
  "title": "My First Post",
  "description": "Introduction",
  "published": "2026-11-01T12:00:00Z",
  "visibility": "PUBLIC"
}
```

**Response fields:**

| Field | Type | Description |
|---|---|---|
| `id` | URL string | Unique entry ID |
| `author` | object | Author details: `type` (string, `"author"`), `id` (URL, author ID), `host` (URL, API host), `displayName` (string, display name), `web` (URL, profile page), `github` (URL string, GitHub link or empty), and `profileImage` (URL string, image link or empty) |
| `contentType` | string | Content format |
| `content` | string | Saved content |
| `title` | string | Entry title |
| `description` | string | Entry description |
| `published` | datetime string | Creation timestamp |
| `visibility` | string | Entry visibility |

**Example 2 — Create a CommonMark entry with an image link**

Request: `POST /api/authors/abc123/entries/`

```json
{
  "title": "My Weekend",
  "description": "Weekend activities",
  "contentType": "text/markdown",
  "content": "# My Weekend\n\nI played **soccer**!\n\n![Logo](https://www.python.org/static/img/python-logo.png)",
  "visibility": "PUBLIC"
}
```

**Response:** `201 Created`

```json
{
  "id": "http://localhost:8000/api/authors/abc123/entries/post789",
  "author": {
    "type": "author",
    "id": "http://localhost:8000/api/authors/abc123",
    "host": "http://localhost:8000/api/",
    "displayName": "Jack",
    "web": "http://localhost:8000/authors/abc123",
    "github": "",
    "profileImage": ""
  },
  "contentType": "text/markdown",
  "content": "# My Weekend\n\nI played **soccer**!\n\n![Logo](https://www.python.org/static/img/python-logo.png)",
  "title": "My Weekend",
  "description": "Weekend activities",
  "published": "2026-11-01T12:05:00Z",
  "visibility": "PUBLIC"
}
```

**Example 3 — Create an image entry**

Request: `POST /api/authors/abc123/entries/`

```json
{
  "title": "My Picture",
  "description": "A photo",
  "contentType": "image/png;base64",
  "content": "iVBORw0KGgoAAAANSUhEUg...",
  "visibility": "PUBLIC"
}
```

**Response:** `201 Created`, returning the created entry with its ID, author, content type, encoded image content, and other entry fields.

The base64 content shown here is shortened for readability.

**Error responses:**

| Status | Meaning |
|---|---|
| `400 Bad Request` | Invalid or missing fields, empty content, invalid base64, or `DELETED` visibility |
| `401 Unauthorized` | User is not logged in |
| `403 Forbidden` | User attempts to create an entry for another author |
| `404 Not Found` | Author does not exist |

**Example error — `403 Forbidden`:**

```json
{
  "detail": "You cannot create entries for another author."
}
```

**Pagination:** Not applicable because POST creates one entry at a time.

### PUT — Edit Entry

**Endpoint:** `PUT /api/authors/{AUTHOR_SERIAL}/entries/{ENTRY_SERIAL}`

**Purpose:** Updates an existing entry. Use PUT to fix mistakes or change an entry's content, title, description, or visibility. Use POST instead to create a new entry.

**Full replacement:** PUT updates an existing entry using a complete set of editable fields, rather than a partial update. Include all required fields, even if some values are unchanged. The original entry ID, author, and publication date are preserved.

**Authentication:** Required. Authors can only edit their own entries. Deleted entries cannot be edited.

**Request fields:**

| Field | Type | Required | Description |
|---|---|---|---|
| `title` | string | Yes | Updated entry title |
| `description` | string | No | Updated description |
| `contentType` | string | Yes | `text/plain`, `text/markdown`, or a supported base64 content type |
| `content` | string | Yes | Updated content; cannot be empty |
| `visibility` | string | Yes | `PUBLIC`, `UNLISTED`, or `FRIENDS` |

**Example 1 — Edit your own entry**

Request: `PUT /api/authors/abc123/entries/post456`

```json
{
  "title": "Updated Soccer Post",
  "description": "A post about soccer",
  "contentType": "text/plain",
  "content": "I love playing soccer with my friends!",
  "visibility": "PUBLIC"
}
```

**Response:** `200 OK`

```json
{
  "id": "http://localhost:8000/api/authors/abc123/entries/post456",
  "author": {
    "type": "author",
    "id": "http://localhost:8000/api/authors/abc123",
    "host": "http://localhost:8000/api/",
    "displayName": "Jack",
    "web": "http://localhost:8000/authors/abc123",
    "github": "",
    "profileImage": ""
  },
  "contentType": "text/plain",
  "content": "I love playing soccer with my friends!",
  "title": "Updated Soccer Post",
  "description": "A post about soccer",
  "published": "2026-11-01T12:00:00Z",
  "visibility": "PUBLIC"
}
```

The entry keeps its original ID and publication date. Its content is updated rather than creating another entry.

**Example 2 — Attempt to edit another author's entry**

Jack sends a PUT request to an entry owned by Justin.

**Response:** `403 Forbidden`

```json
{
  "detail": "You cannot modify another author's entry."
}
```

The entry remains unchanged.

**Error responses:**

| Status | Meaning |
|---|---|
| `400 Bad Request` | Missing or invalid fields, empty content, invalid base64, or invalid visibility |
| `401 Unauthorized` | User is not authenticated |
| `403 Forbidden` | User attempts to edit another author's entry |
| `404 Not Found` | Entry does not exist or has already been deleted |

**Pagination:** Not applicable because PUT updates one entry at a time.

### DELETE — Delete Entry

**Endpoint:** `DELETE /api/authors/{AUTHOR_SERIAL}/entries/{ENTRY_SERIAL}`

**Purpose:** Deletes an existing entry. Use DELETE to remove an outdated or unwanted entry. Use PUT instead if the entry only needs editing.

**Authentication:** Required. Authors can only delete their own entries. Entries that have already been deleted cannot be deleted again.

**Request body:** None. The entry is identified by `AUTHOR_SERIAL` and `ENTRY_SERIAL` in the URL.

**Example 1 — Delete your own entry**

Request: `DELETE /api/authors/abc123/entries/post456`

**Response:** `204 No Content`

The entry is soft-deleted by changing its `visibility` to `DELETED`. The entry remains in the database but is no longer accessible to regular users.

The response has no JSON body.

**Example 2 — Attempt to delete another author's entry**

Jack attempts to delete an entry belonging to Justin.

Request: `DELETE /api/authors/abc123/entries/post789`

**Response:** `403 Forbidden`

```json
{
  "detail": "You cannot modify another author's entry."
}
```

The entry remains unchanged.

**Error responses:**

| Status | Meaning |
|---|---|
| `401 Unauthorized` | User is not authenticated |
| `403 Forbidden` | User attempts to delete another author's entry |
| `404 Not Found` | Entry does not exist or has already been deleted |

**Example — Deleting an already-deleted entry**

Response: `404 Not Found`

```json
{
  "detail": "Entry not found."
}
```

**Pagination:** Not applicable because DELETE operates on one entry at a time.