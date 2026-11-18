# Follows API

Following authors, approving or denying follow requests, and seeing followers, following and friends.
Code: `social/follows.py`, follow views in `social/views.py`, remote follows in `social/entry_federation.py`, Tests: `social/tests/test_following.py`, `social/tests/test_remote_follows.py`.

## Conventions

- `AUTHOR_SERIAL`: the last part of a local author's id, e.g. `111`.
- `FOREIGN_AUTHOR_FQID`: another author's full id, **percent-encoded** (`:` becomes `%3A`, `/` becomes `%2F`). For example, the id `http://localhost:8000/api/authors/222` is written as `http%3A%2F%2Flocalhost%3A8000%2Fapi%2Fauthors%2F222`.
- You must be logged in (`403` otherwise) and can only use your own `AUTHOR_SERIAL` (`403` otherwise). The exception is `GET .../followers/{FOREIGN_AUTHOR_FQID}/`, which any logged-in caller may use.
- A trailing `/` is required. Unlisted methods return `405`. An unknown `AUTHOR_SERIAL` returns `404`.
- No endpoint is paginated: lists return everything.
- A follow counts only once it's approved. Pending requests appear only in `follow_requests`. The exception is following a remote author: node will count it right away (spec requirement)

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

**PUT**: send a follow request; the other author must approve it. (To approve someone following *you*, use PUT on `followers`.) `201` with a follow request object if new; `200` if it already existed, so repeating is safe; `400` if you try to follow yourself; `404` `{"detail": "No such author."}` if the author doesn't exist. For a remote author, also `502` if their node can't be reached; nothing is saved so you can try again.

- Example: `PUT /api/authors/111/following/http%3A%2F%2Flocalhost%3A8000%2Fapi%2Fauthors%2F222/` -> `201` `{follow request object}`
- Example: Greg follows himself -> `400` `{"detail": "Authors can't follow themselves"}`
- Example: Greg follows Steph on node B -> `201` `{"follow request object"}`, and the request is sent to Steph's inbox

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

### `/follow/`

**POST**: form endpoint used by the website, not JSON; use PUT on `following/{FOREIGN_AUTHOR_FQID}/` from code. Follows a remote author by their full id, sent as the form field `author_id`. Used by the "Follow a remote author" dropdown and the "Follow back" button on your own profile page. The dropdown lists authors from every connected node, fetched from each node's `GET /api/authors/` with Basic Auth; authors you already follow are left out, and nodes that can't be reached are skipped.

Always redirects back to your profile. On success the author appears under Following; on failure the profile shows the error, e.g. "No such author." or "Could not reach the author's node.". Not logged in redirects to the login page.

- Example: Greg picks Steph from the dropdown and clicks follow -> `302` to `/authors/111/`, and Steph is listed under Following
- Example: Greg clicks "Follow back" next to Steph in his Followers list -> same as above

## Remote follows

Following a remote author uses the same endpoints. The nodes send follow requests to each other's inboxes, using Basic Auth credentials from **Remote nodes** (see `docs/remote_nodes.md`).

Example: Greg is on our node; Steph is on node B (`http://node-b.example.com/api/authors/333`).

**Sending:** `PUT /api/authors/111/following/{steph}/`
1. Our node fetches and saves Steph's author object from node B (`404` if it can't).
2. The follow counts right away. The spec says "A's node can assume that A is following B, even before author B accepts or denies the request."
3. Our node POSTs a follow request object to `http://node-b.example.com/api/authors/333/inbox`. If node B doesn't answer with a `2xx`, the follow is removed and Greg gets `502`.

**Receiving:** node B POSTs a follow request object to `/api/authors/222/inbox/`
Our node saves the requester's author object and a pending request. Lara approves or denies like a local one. 

| Status | Meaning |
|---|---|
| `200` | Saved (repeating is safe) |
| `400` | Missing IDs, `object` isn't this inbox's author, or `actor` isn't from the sending node |
| `403` | Caller isn't a remote node |
| `404` | Unknown `AUTHOR_SERIAL` |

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
| Follow a remote author | `PUT /api/authors/111/following/{steph}/` -> `201`; Greg follows Steph right away, and node B receives the request in Steph's inbox. Once they accept, node B sends her entries to Greg's inbox |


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

**Federation:** After an entry is successfully edited, the node sends the updated entry to the appropriate remote inboxes using `sync_edited_entry()`, so remote nodes can update their copies.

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

**Federation:** After an entry is deleted, the node sends a deletion notification to previously notified remote inboxes using `sync_edited_entry()`, so remote nodes can hide their copies.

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

### GET — Get One Entry

**Endpoints:**

- `GET /api/authors/{AUTHOR_SERIAL}/entries/{ENTRY_SERIAL}`: an entry hosted on this node.
- `GET /api/entries/{ENTRY_FQID}`: any entry this node has, including copies other nodes sent to it. `ENTRY_FQID` is the entry's full id, percent-encoded (an unencoded id also works).

**Purpose:** Reads a single entry, e.g. when someone opens a shared link to a public or unlisted entry. Use the FQID form when you only have the entry's full id, such as for an entry from another node. Use the list, stream or browse endpoints below to show many entries.

**Authentication:** Optional. Public and unlisted entries can be read by anyone with the URL, including logged-out users. Friends-only entries need you to be logged in as the author or one of their friends. See **Visibility rules** below.

**Request body:** None.

**Example 1 — Read a public entry from its link**

Request: `GET /api/authors/abc123/entries/post456`

**Response:** `200 OK`

```json
{
  "type": "entry",
  "id": "http://localhost:8000/api/authors/abc123/entries/post456",
  "web": "http://localhost:8000/authors/abc123/entries/post456",
  "title": "My First Post",
  "description": "Introduction",
  "contentType": "text/plain",
  "content": "Hello everyone!",
  "author": {
    "type": "author",
    "id": "http://localhost:8000/api/authors/abc123",
    "host": "http://localhost:8000/api/",
    "displayName": "Jack",
    "web": "http://localhost:8000/authors/abc123",
    "github": "",
    "profileImage": ""
  },
  "comments": {
    "type": "comments",
    "id": "http://localhost:8000/api/authors/abc123/entries/post456/comments",
    "web": "http://localhost:8000/authors/abc123/entries/post456",
    "page_number": 1,
    "size": 5,
    "count": 0,
    "src": []
  },
  "likes": {
    "type": "likes",
    "id": "http://localhost:8000/api/authors/abc123/entries/post456/likes",
    "web": "http://localhost:8000/authors/abc123/entries/post456",
    "page_number": 1,
    "size": 50,
    "count": 0,
    "src": []
  },
  "published": "2026-11-01T12:00:00Z",
  "visibility": "PUBLIC"
}
```

**Example 2 — Read an unlisted entry while logged out**

Request: `GET /api/authors/abc123/entries/post777`, where `post777` is `UNLISTED`.

**Response:** `200 OK` with the entry. Anyone with the link can read an unlisted entry; it just doesn't show in strangers' streams.

**Example 3 — Read an entry from another node by its full id**

Request: `GET /api/entries/https%3A%2F%2Fnode-b.example.com%2Fapi%2Fauthors%2F333%2Fentries%2F999`

**Response:** `200 OK` with this node's copy of Steph's entry, in the same shape as Example 1.

**Example 4 — Someone who isn't a friend reads a friends-only entry**

Request: `GET /api/authors/abc123/entries/post888`, where `post888` is `FRIENDS`, sent by Greg, who only follows Jack.

**Response:** `404 Not Found`. This is the same response as for an entry that doesn't exist, so Greg can't tell it exists.

**Response fields:**

| Field | Type | Example | Description |
|---|---|---|---|
| `type` | string | `"entry"` | Always `"entry"` |
| `id` | URL string | `"http://localhost:8000/api/authors/abc123/entries/post456"` | The entry's permanent id. Entries from other nodes keep their original id |
| `web` | URL string | `"http://localhost:8000/authors/abc123/entries/post456"` | The entry's HTML page. This is the link to share over email, Discord, Slack, etc. |
| `title` | string | `"My First Post"` | Entry title |
| `description` | string | `"Introduction"` | Short summary, or `""` |
| `contentType` | string | `"text/plain"` | How to display `content` |
| `content` | string | `"Hello everyone!"` | Text, CommonMark, or base64 image data |
| `author` | object | see Example 1 | The author object of who wrote it |
| `comments` | object | see Example 1 | First 5 comments, newest first. `count` is the total. For a friends-only entry, only `type`, `id` and `web` are shown unless you can see the entry |
| `likes` | object | see Example 1 | First 50 likes, with the same rules as `comments` |
| `published` | datetime string | `"2026-11-01T12:00:00Z"` | When it was first published; editing doesn't change it |
| `visibility` | string | `"PUBLIC"` | `PUBLIC`, `UNLISTED` or `FRIENDS`. `DELETED` entries are never returned |

**Error responses:**

| Status | Meaning |
|---|---|
| `404 Not Found` | The entry doesn't exist, is deleted, or you aren't allowed to see it. The serial form has an empty body; the FQID form returns `{"detail": "Not found."}` |
| `405 Method Not Allowed` | PUT or DELETE on the FQID form. Edit or delete through `/api/authors/{AUTHOR_SERIAL}/entries/{ENTRY_SERIAL}` instead |

**Pagination:** Not applicable because GET returns one entry.

### GET — List an Author's Entries

**Endpoint:** `GET /api/authors/{AUTHOR_SERIAL}/entries/`

**Purpose:** Returns one author's entries, newest first, filtered to what the caller may see. Authors use it to find all their own entries (to edit them, review them or get their links); others use it to see an author's entries on their profile. Use `/api/stream/` instead for a feed from many authors. Other nodes shouldn't need it, because entries are pushed to their inboxes.

**Authentication:** Optional. What you see depends on who you are:

| Caller | Sees |
|---|---|
| Not logged in, or a stranger | `PUBLIC` |
| Follower | `PUBLIC`, `UNLISTED` |
| Friend | `PUBLIC`, `UNLISTED`, `FRIENDS` |
| The author | All of their own entries except deleted ones |
| Staff | All entries except deleted ones |

**Query parameters:**

| Parameter | Type | Required | Example | Description |
|---|---|---|---|---|
| `page` | integer | No | `2` | Which page to return, counting from 1. Defaults to `1`. A page past the end returns the last page; a value that isn't a number returns page 1 |
| `size` | integer | No | `5` | How many entries per page. Defaults to `10`. Must be a positive whole number |

**Example 1 — Jack reads his own entries**

Request: `GET /api/authors/abc123/entries/`

**Response:** `200 OK`

```json
{
  "entries": [
    {entry object, "visibility": "FRIENDS", "published": "2026-11-03T08:00:00Z"},
    {entry object, "visibility": "UNLISTED", "published": "2026-11-02T09:00:00Z"},
    {entry object, "visibility": "PUBLIC", "published": "2026-11-01T12:00:00Z"}
  ]
}
```

Jack sees all three, because an author's own entries are always visible to them until deleted.

**Example 2 — Greg, a follower, reads Jack's entries**

**Response:** `200 OK` with the `UNLISTED` and `PUBLIC` entries only.

**Example 3 — The same request while logged out**

**Response:** `200 OK` with the `PUBLIC` entry only.

**Example 4 — Get the second page of 5**

Request: `GET /api/authors/abc123/entries/?page=2&size=5`

**Response:** `200 OK` with entries 6 to 10.

**Response fields:**

| Field | Type | Description |
|---|---|---|
| `entries` | list of objects | The entries on this page, newest first, each with the same fields as GET — Get One Entry. Empty if there are none you can see |

**Error responses:**

| Status | Meaning |
|---|---|
| `404 Not Found` | No author has that `AUTHOR_SERIAL` |

**Pagination:** Paginated with `page` and `size`, as described above. No total count is returned, so to get every entry, keep increasing `page` until a page has fewer than `size` entries.

### GET — Entry Image

**Endpoints:**

- `GET /api/authors/{AUTHOR_SERIAL}/entries/{ENTRY_SERIAL}/image`: an image hosted on this node.
- `GET /api/entries/{ENTRY_FQID}/image`: any image entry this node has, including images other nodes sent to it.

**Purpose:** Returns an image entry (`image/png;base64` or `image/jpeg;base64`) as actual image bytes rather than JSON. This is how images hosted on this node are used in CommonMark entries and `<img>` tags. Use GET — Get One Entry instead if you want the base64 text.

**Using a hosted image in CommonMark:** link to the image entry's **full** id followed by `/image`. The image entry's page shows the exact text to copy, e.g.

```
![My cat](http://localhost:8000/api/authors/abc123/entries/img789/image)
```

Relative links (`/api/authors/...`) work on this node but break on other nodes. When this node displays an entry that links to an image another node sent it, the image is loaded from this node's own copy at `/api/entries/{ENTRY_FQID}/image`.

**Authentication:** Optional. The same visibility rules as the image entry itself, so a friends-only image only loads for the author and their friends, even when it's linked from a public entry.

**Request body:** None.

**Example 1 — Load a public PNG**

Request: `GET /api/authors/abc123/entries/img789/image`

**Response:** `200 OK`, header `Content-Type: image/png`, and the binary image data as the body.

**Example 2 — Load an image another node sent to this node**

Request: `GET /api/entries/https%3A%2F%2Fnode-b.example.com%2Fapi%2Fauthors%2F333%2Fentries%2Fpic1/image`

**Response:** `200 OK`, header `Content-Type: image/jpeg`, and the image bytes. They come from this node's stored copy, so this works even when node B is offline.

**Example 3 — Someone who isn't a friend loads a friends-only image**

**Response:** `404 Not Found`

**Example 4 — The entry isn't an image**

Request: `GET /api/authors/abc123/entries/post456/image`, where `post456` is `text/plain`.

**Response:** `404 Not Found`

**Response fields:** None. The body is the raw image, and `Content-Type` is `image/png` or `image/jpeg`.

**Error responses:**

| Status | Meaning |
|---|---|
| `404 Not Found` | The entry isn't a PNG or JPEG (including `application/base64`), is deleted, doesn't exist, or you aren't allowed to see it |

**Pagination:** Not applicable because GET returns one image.

### GET — Stream

**Endpoint:** `GET /api/stream/` (HTML page: `/stream/`)

**Purpose:** Every entry the logged-in author should know about, newest first, in one feed. This is a local API that the spec leaves to each team. Use GET — Browse Public Entries for public entries only, or GET — List an Author's Entries for one author.

**Authentication:** Optional. Logged out, you get public entries only.

**What's included:**

| Entry | In your stream when |
|---|---|
| `PUBLIC` | Always, for every author on this node and every public entry other nodes sent to it |
| `UNLISTED` | You follow the author (approved), or it's your own |
| `FRIENDS` | You and the author are friends (both follow each other, both approved), or it's your own. For a friends-only entry from another node, it must also have been sent to your inbox |
| `DELETED` | Never |

Opening an unlisted entry from a link doesn't add it to your stream. Staff get the same stream as everyone else.

**Query parameters:**

| Parameter | Type | Required | Example | Description |
|---|---|---|---|---|
| `page` | integer | No | `2` | Which page to return, counting from 1. Defaults to `1`. A page past the end returns the last page |
| `size` | integer | No | `20` | How many entries per page. Defaults to `10`, at most `100`. Anything that isn't a positive number uses `10` |

**Example 1 — Greg follows Jack and is friends with Lara**

Request: `GET /api/stream/`

**Response:** `200 OK`

```json
{
  "entries": [
    {entry object: Lara's FRIENDS entry},
    {entry object: Jack's UNLISTED entry},
    {entry object: Steph's PUBLIC entry from node B},
    {entry object: Justin's PUBLIC entry}
  ]
}
```

Greg doesn't follow Justin or Steph, but he sees their public entries because everyone sees public entries in their stream.

**Example 2 — Logged out**

Request: `GET /api/stream/`

**Response:** `200 OK` with only `PUBLIC` entries.

**Response fields:**

| Field | Type | Description |
|---|---|---|
| `entries` | list of objects | The entries on this page, newest first, each with the same fields as GET — Get One Entry |

**Error responses:**

| Status | Meaning |
|---|---|
| `405 Method Not Allowed` | A method other than GET was used |

**Pagination:** Paginated with `page` and `size`, as described above.

### GET — Browse Public Entries

**Endpoint:** `GET /api/entries/` (HTML page: `/entries/`)

**Purpose:** Every `PUBLIC` entry this node has, from any author, newest first, so you can see what's going on beyond the authors you follow. Use GET — Stream instead to also see unlisted and friends-only entries you're allowed to see.

**Authentication:** Not required. Everyone, including staff, sees the same thing: `PUBLIC` entries only.

**Query parameters:** The same `page` and `size` as GET — Stream.

**Example 1 — Get the two newest public entries**

Request: `GET /api/entries/?size=2`

**Response:** `200 OK`

```json
{
  "entries": [
    {entry object: newest public entry},
    {entry object: second newest public entry}
  ]
}
```

**Example 2 — An invalid size**

Request: `GET /api/entries/?size=abc`

**Response:** `200 OK` with up to 10 entries; the default size is used.

**Response fields:**

| Field | Type | Description |
|---|---|---|
| `entries` | list of objects | Public entries on this page, newest first, each with the same fields as GET — Get One Entry |

**Error responses:**

| Status | Meaning |
|---|---|
| `405 Method Not Allowed` | A method other than GET was used |

**Pagination:** Paginated with `page` and `size`, the same as GET — Stream.

### Entry Federation — Sending New Entries and Images

Entries are **pushed**: when an author creates an entry, this node POSTs it to the inbox of every remote author who should have it. Other nodes never need to pull entries from this node. The Inbox API below describes the receiving side.

**When it happens:** after every successful create, through `POST /api/authors/{AUTHOR_SERIAL}/entries/` and through the create-entry web page.

**Who it's sent to:**

| Visibility | Sent to |
|---|---|
| `PUBLIC`, `UNLISTED` | Every remote author with an approved follow of the author (friends are followers too) |
| `FRIENDS` | Every remote friend (both follow each other, both approved) |

- **Local authors** aren't sent anything; they read the entry from this node's database.
- **Follows must already be approved:** the entry goes to the followers approved when it was created. Older entries aren't sent automatically when someone new follows. To catch them up, or to retry sends that failed, a node admin runs `python manage.py sync_federation` (on Heroku: `heroku run python manage.py sync_federation -a <app>`), which resends every local entry to its current audience. Editing an old entry also sends it to the current audience.
- **Per-inbox access:** the receiving node keeps one copy of each entry, but it remembers which of its authors' inboxes received it. A friends-only copy is shown only to those authors.

**What is sent:** the entry object (the same fields as GET — Get One Entry) plus an `updated` timestamp (ISO 8601), so the receiving node can ignore an older version that arrives after a newer one.

**Sending images**

- **Image entries** (`image/png;base64`, `image/jpeg;base64`) are sent like any other entry.
- **Images linked from CommonMark:** when a CommonMark entry links to one of this node's image entries (`{image entry id}/image`), the image entry is sent too. It goes only to authors who received the text entry **and** are allowed to see the image under its own visibility.
- **Not sent as images:** deleted images, `application/base64` entries, images hosted elsewhere (e.g. imgur), and links inside `text/plain` entries.
- **How the other node shows them:** it serves its copy from its own `/api/entries/{ENTRY_FQID}/image`, so remote users don't need to log in to this node.

**Example 1 — Jack posts a public entry and Steph on node B follows him**

1. Jack: `POST /api/authors/abc123/entries/` with `"visibility": "PUBLIC"` -> `201`
2. This node: `POST https://node-b.example.com/api/authors/333/inbox` with the entry object, using node B's Basic Auth credentials -> `200`
3. The entry appears in Steph's stream on node B.

**Example 2 — A public CommonMark entry with a friends-only image**

Jack's `PUBLIC` entry contains `![pic](http://localhost:8000/api/authors/abc123/entries/img789/image)`, and `img789` is `FRIENDS`. Steph (a follower) and Lara (a friend) are both on node B.

| Sent | To Steph's inbox | To Lara's inbox |
|---|---|---|
| The text entry | Yes | Yes |
| The image entry `img789` | No | Yes |

Lara sees the picture; Steph sees the text with a broken image.

**Example 3 — Node B is down**

Jack's create still returns `201`. The send to node B fails quietly and nothing is recorded for that inbox. Running `sync_federation` later sends it again.

**Sending details:**

- **Method and auth:** `POST` to `{REMOTE_AUTHOR_FQID}/inbox`, with HTTP Basic Auth using the outbound credentials under **Remote nodes**. Nodes that aren't listed, or whose outbound sharing is off, are skipped.
- **Timeouts:** a node that doesn't connect within 3 seconds or reply within 5 is skipped for the rest of that delivery, so a slow node can't hang the author's request.
- **Records:** every accepted send (any `2xx`) is saved in `EntryRecipient`, so later edits and deletes reach the same inboxes.



### Entry Federation — Edits and Deletions

When an author edits or deletes an entry, the node sends the change to remote inboxes so other nodes can update their copies.

**Edited entries**

After a successful PUT request, the node calls `sync_edited_entry()` to send the updated entry to the appropriate remote inboxes.

The entry keeps its original ID and publication date. The updated entry is sent as JSON using `EntrySerializer`.

**Deleted entries**

After a successful DELETE request, the entry's visibility is changed to `DELETED`.

The node sends a deletion notification to previously notified remote inboxes. The notification uses the same entry structure, but with these fields changed:

```json
{
  "title": "",
  "description": "",
  "content": "",
  "visibility": "DELETED"
}
```

This tells the receiving node to hide the entry without exposing its previous content.

**Sending to remote inboxes**

- **Method:** `POST`
- **Endpoint:** `{REMOTE_AUTHOR_FQID}/inbox`
- **Authentication:** HTTP Basic Auth with the remote node's configured credentials
- **Request body:** JSON entry object
- **Success:** Any `2xx` response is treated as accepted

The node records successful deliveries in `EntryRecipient` so that future edits and deletions can be sent to the same inboxes.

If the remote node cannot be reached or rejects the request, the sending function returns `False` instead of failing the author's edit or delete request.

### Visibility rules

Who can see an entry, for every entry endpoint and page above. The same rules apply to images, and to entries from other nodes, which keep their original visibility.

| Requester | `PUBLIC` | `UNLISTED` | `FRIENDS` | `DELETED` |
|---|---|---|---|---|
| Not logged in | Stream, browse, author list, link | Link only | `404` | `404` |
| Stranger | Stream, browse, author list, link | Link only | `404` | `404` |
| Follower (approved) | Everywhere | Stream, author list, link | `404` | `404` |
| Friend (both follow, both approved) | Everywhere | Everywhere | Stream, author list, link | `404` |
| The author | Everywhere | Everywhere | Everywhere | `404`; only in Django admin |
| Node admin (staff) | Everywhere | Author list, link | Author list, link | `404`; only in Django admin |

- **Pending requests:** a pending follow request grants nothing.
- **Unfollowing:** access ends right away, because following and friendship are checked on every request.
- **Deleting:** sets `visibility` to `DELETED`. The row stays in the database, so the node admin can still see it under **Entries** in Django admin (`/admin/`), but it's gone from every API response and page.
- **Entries from other nodes:**
  - A friends-only copy is shown only to the local authors whose inbox it was sent to.
  - If the other node removes everyone's access (e.g. the author changes it from public to friends-only), the copy is hidden from the stream, browse and links.

### User story examples

Jack is `abc123` on this node. Greg follows Jack. Jack and Lara are friends. Justin is a stranger. Steph is on node B (`https://node-b.example.com/api/authors/333`) and follows Jack.

| Story | API calls |
|---|---|
| Entries can be images | `POST /api/authors/abc123/entries/` with `"contentType": "image/png;base64"` -> `201` |
| Images hosted on my node for CommonMark | `GET /api/authors/abc123/entries/img789/image` -> `200` with image bytes; use `![x](http://localhost:8000/api/authors/abc123/entries/img789/image)` in a CommonMark entry |
| Public entries | A `PUBLIC` entry appears in `GET /api/stream/` and `GET /api/entries/` for everyone, including when logged out |
| Unlisted entries | Greg's `GET /api/stream/` includes it; Justin's doesn't, but Justin's `GET /api/authors/abc123/entries/{ENTRY_SERIAL}` -> `200` |
| Friends-only entries | Lara's `GET /api/stream/` includes it; Greg's and Justin's `GET /api/authors/abc123/entries/{ENTRY_SERIAL}` -> `404` |
| Friends see friends-only, unlisted and public in their stream | Lara's `GET /api/stream/` includes all three of Jack's entries |
| Followers see unlisted and public in their stream | Greg's `GET /api/stream/` includes Jack's `UNLISTED` and `PUBLIC` entries, not `FRIENDS` |
| Everyone sees public entries in their stream | Justin's and a logged-out `GET /api/stream/` include Jack's `PUBLIC` entry |
| Public and unlisted visible with a link | Logged out: `GET /api/authors/abc123/entries/{ENTRY_SERIAL}` -> `200` for both |
| Non-friends can't see friends-only entries and images | Greg: `GET .../entries/{ENTRY_SERIAL}` and `GET .../entries/{ENTRY_SERIAL}/image` -> `404` |
| Only the node admin sees deleted entries | After `DELETE`, every API GET -> `404` (even for Jack); the entry is still listed in Django admin |
| My entries are always visible to me until deleted | Jack's `GET /api/authors/abc123/entries/` includes his `UNLISTED` and `FRIENDS` entries |
| Deleted entries stay in the database | After `DELETE`, the row still exists with `visibility` `DELETED` in Django admin |
| Get a link to a public or unlisted entry | The entry's `web` field, e.g. `http://localhost:8000/authors/abc123/entries/post456` |
| Browse public entries of everyone | `GET /api/entries/?page=1&size=10` |
| Send my entries to remote followers and friends | Jack creates a `PUBLIC` entry -> this node POSTs it to `https://node-b.example.com/api/authors/333/inbox`; it appears in Steph's stream on node B |
| Push images to users on other nodes | Jack's `PUBLIC` CommonMark entry links to `img789` -> both entries are POSTed to Steph's inbox; node B serves the picture from its own `/api/entries/{ENTRY_FQID}/image` |


# Authors API

Code: `api_authors`, `api_authorprofile`, `api_editprofile`, `authorprofile` and `editprofile` in `social/views.py`. Tests: `social/tests/test_authors.py`, `social/tests/tests_profile_permissions.py`.

### GET — List Authors

**Endpoint:** `GET /api/authors/`

**Purpose:** Returns the authors hosted on this node, one page at a time, e.g. so another node can discover who lives here. Use GET on `/api/authors/{AUTHOR_SERIAL}/` instead to get one author.

**Authentication:** Not required. Only active (admin-approved) local authors are listed; accounts waiting for approval and remote authors are not.

**Query parameters:**

| Parameter | Type | Required | Description |
|---|---|---|---|
| `page` | integer | No | Which page to return, counting from 1. Defaults to `1` |
| `size` | integer | No | How many authors per page. Defaults to `10` |

Authors are ordered by when their account was created, oldest first, so pages stay stable. If `page` or `size` isn't a positive number, the default is used.

**Example 1 — Get the first page**

Request: `GET /api/authors/`

**Response:** `200 OK`

```json
{
  "type": "authors",
  "authors": [
    {
      "id": "http://localhost:8000/api/authors/abc123",
      "displayName": "Jack",
      "profileImage": "https://i.imgur.com/k7XVwpB.jpeg",
      "github": "https://github.com/jack",
      "type": "author",
      "host": "http://localhost:8000/api/",
      "web": "http://localhost:8000/authors/abc123"
    },
    {
      "id": "http://localhost:8000/api/authors/def456",
      "displayName": "Justin",
      "profileImage": "",
      "github": "",
      "type": "author",
      "host": "http://localhost:8000/api/",
      "web": "http://localhost:8000/authors/def456"
    }
  ]
}
```

**Response fields:**

| Field | Type | Description |
|---|---|---|
| `type` | string | Always `"authors"` |
| `authors` | list of objects | The authors on this page, each with the same fields as GET Author Profile below. Empty if the page is past the end |

**Example 2 — Get a specific page**

Request: `GET /api/authors/?page=10&size=5`

**Response:** `200 OK` with authors 46 to 50 (the 10th group of 5).

**Example 3 — Ask for a page past the end**

There are only 2 authors.

Request: `GET /api/authors/?page=5&size=1`

**Response:** `200 OK`

```json
{
  "type": "authors",
  "authors": []
}
```

**Error responses:**

| Status | Meaning |
|---|---|
| `405 Method Not Allowed` | A method other than GET was used |

**Pagination:** Paginated with `page` and `size`, as described above. To get every author, keep increasing `page` until `authors` is empty.

### GET — Get Author Profile

**Endpoint:** `GET /api/authors/{AUTHOR_SERIAL}/`

**Purpose:** Returns a single author's profile, e.g. to show their name, picture, and GitHub link. Use PUT instead to change your own profile.

**Authentication:** Not required. Anyone can view a profile, logged in or not. `AUTHOR_SERIAL` is the last part of the author's ID; it is generated when the account is created and never changes.

**Request body:** None. The author is identified by `AUTHOR_SERIAL` in the URL.

**Example 1 — Get an author's profile**

Request: `GET /api/authors/abc123/`

**Response:** `200 OK`

```json
{
  "id": "http://localhost:8000/api/authors/abc123",
  "displayName": "Jack",
  "profileImage": "https://i.imgur.com/k7XVwpB.jpeg",
  "github": "https://github.com/jack",
  "type": "author",
  "host": "http://localhost:8000/api/",
  "web": "http://localhost:8000/authors/abc123"
}
```

**Response fields:**

| Field | Type | Description |
|---|---|---|
| `id` | URL string | The author's unique full ID; it never changes |
| `displayName` | string | Name to show in the UI |
| `profileImage` | URL string | Profile picture link, or empty |
| `github` | URL string | GitHub profile link, or empty |
| `type` | string | Always `"author"` |
| `host` | URL string | API root of the author's node |
| `web` | URL string | The author's HTML profile page |

**Example 2 — Get an author with no picture or GitHub**

Request: `GET /api/authors/def456/`

**Response:** `200 OK`

```json
{
  "id": "http://localhost:8000/api/authors/def456",
  "displayName": "Justin",
  "profileImage": "",
  "github": "",
  "type": "author",
  "host": "http://localhost:8000/api/",
  "web": "http://localhost:8000/authors/def456"
}
```

**Error responses:**

| Status | Meaning |
|---|---|
| `404 Not Found` | No author has that `AUTHOR_SERIAL` |
| `405 Method Not Allowed` | A method other than GET or PUT was used |

**Pagination:** Not applicable because GET returns one author.

### PUT — Edit Author Profile

**Endpoint:** `PUT /api/authors/{AUTHOR_SERIAL}/`

**Purpose:** Updates your own profile. Use PUT from code or other clients; in the browser, use the edit profile page instead (see the POST endpoint below).

**Authentication:** Required. Authors can only edit their own profile.

**Request fields:** Send any of these as JSON. Only the fields you send are changed.

| Field | Type | Required | Description |
|---|---|---|---|
| `displayName` | string | No | New display name |
| `profileImage` | URL string | No | New profile picture link |
| `github` | URL string | No | New GitHub profile link |

`id` is ignored if sent, so an author's ID cannot be changed. `description` is not part of the author object, so it can only be changed on the edit profile page.

**Example 1 — Change your display name**

Request: `PUT /api/authors/abc123/`

```json
{
  "displayName": "Jack Smith"
}
```

**Response:** `200 OK`

```json
{
  "id": "http://localhost:8000/api/authors/abc123",
  "displayName": "Jack Smith",
  "profileImage": "https://i.imgur.com/k7XVwpB.jpeg",
  "github": "https://github.com/jack",
  "type": "author",
  "host": "http://localhost:8000/api/",
  "web": "http://localhost:8000/authors/abc123"
}
```

The response is the updated author, with the same fields as GET. Fields that were not sent keep their old values.

**Example 2 — Change your picture and GitHub**

Request: `PUT /api/authors/abc123/`

```json
{
  "profileImage": "https://i.imgur.com/new.png",
  "github": "https://github.com/jacksmith"
}
```

**Response:** `200 OK`, with `profileImage` and `github` updated.

**Example 3 — Attempt to edit another author's profile**

Justin attempts to edit Jack's profile.

Request: `PUT /api/authors/abc123/`

```json
{
  "displayName": "Hacked"
}
```

**Response:** `403 Forbidden`

```json
{
  "detail": "You can only edit your own profile."
}
```

The profile remains unchanged.

**Example 4 — Send an invalid URL**

Request: `PUT /api/authors/abc123/`

```json
{
  "github": "not a url"
}
```

**Response:** `400 Bad Request`

```json
{
  "github": ["Enter a valid URL."]
}
```

**Error responses:**

| Status | Meaning |
|---|---|
| `400 Bad Request` | A field is invalid, e.g. not a URL |
| `403 Forbidden` | User is not logged in, or is editing another author's profile |
| `404 Not Found` | No author has that `AUTHOR_SERIAL` |

**Pagination:** Not applicable because PUT updates one author at a time.

### POST — Edit Profile Form

**Endpoint:** `POST /api/authors/{AUTHOR_SERIAL}/edit/`

**Purpose:** Local endpoint used by the edit profile page (`/authors/{AUTHOR_SERIAL}/edit/`). Use PUT instead from code.

**Authentication:** Required. Authors can only edit their own profile, and the form's CSRF token must be sent.

**Request fields:** Sent as form fields, not JSON. All four are required.

| Field | Type | Required | Description |
|---|---|---|---|
| `display_name` | string | Yes | New display name |
| `description` | string | Yes | New bio; may be empty |
| `profile_image` | URL string | Yes | New profile picture link; may be empty |
| `github` | URL string | Yes | New GitHub profile link; may be empty |

**Example 1 — Submit the edit profile form**

Request: `POST /api/authors/abc123/edit/` with `display_name=Jack Smith&description=Hi!&profile_image=&github=`

**Response:** `302 Found`, redirecting to `/authors/abc123/`, which shows the updated profile.

**Example 2 — Attempt to submit another author's form**

Justin submits the form for Jack's profile.

**Response:** `403 Forbidden`. The profile remains unchanged.

**Error responses:**

| Status | Meaning |
|---|---|
| `403 Forbidden` | User is not logged in, is editing another author's profile, or the CSRF token is missing |
| `404 Not Found` | No author has that `AUTHOR_SERIAL` |
| `405 Method Not Allowed` | A method other than POST was used |

**Pagination:** Not applicable because the form updates one author at a time.

### User story examples

| Story | How it works |
|---|---|
| #3 Host multiple authors on my node | `GET /api/authors/` lists every approved author on the node, `?page=2&size=10` gets the next 10 |
| #2 Consistent identity per node | Jack's ID is always `http://localhost:8000/api/authors/abc123`. `GET /api/authors/abc123/` returns it, and it stays the same after PUT, even if a different `id` is sent |
| #4 Public page with my profile information | Page: `/authors/abc123/`. API: `GET /api/authors/abc123/` returns `200` with Jack's profile |
| #6 Profile page shows my public entries (most recent first) | Page: `/authors/abc123/` lists Jack's public entries, newest first. API: `GET /api/authors/abc123/entries/` (see the Entries API) |
| #7 Edit my profile: name, description, picture, and GitHub | `PUT /api/authors/abc123/` with `{"displayName": "Jack Smith"}` returns `200`. Description is edited on the edit profile page |
| #8 Manage my profile in the web browser | Page: `/authors/abc123/edit/` submits to `POST /api/authors/abc123/edit/`, which redirects back to `/authors/abc123/` |

# Inbox API

Code: `inbox` in `social/views.py`, `store_remote_entry` and `store_follow_request` in `social/entry_federation.py`, `NodeBasicAuthentication` in `social/authentication.py`. Tests: `social/tests/test_entry_federation.py`, `social/tests/test_remote_follows.py`, `social/tests/test_node_auth.py`.

### POST — Send to an Author's Inbox

**Endpoint:** `POST /api/authors/{AUTHOR_SERIAL}/inbox` (no trailing slash)

**Purpose:** How another node delivers something to an author on this node: a new, edited or deleted entry from someone they follow, or a follow request. Nothing is kept in a separate "inbox" table; an entry is saved as a normal entry (so it shows in the stream) and a follow request is saved as a pending request (so it shows under Follow requests). Only other nodes use this endpoint. A local author never posts here; to follow someone use PUT on `following/{FOREIGN_AUTHOR_FQID}/`, and to create an entry use POST on `entries/`.

**Authentication:** Required, as a remote node using HTTP Basic Auth. The node sends the header `Authorization: Basic <base64 of username:password>`, using the inbound username and password this node's admin set for it under **Remote nodes** (see `docs/remote-nodes.md`). Inbound must be enabled for that node. A logged-in local author is refused with `403`.

**Request body:** One JSON object. Its `type` decides what happens:

| `type` | What it is | What this node does |
|---|---|---|
| `"entry"` | An entry object | Saves or updates its copy of the entry. `visibility: "DELETED"` hides the copy |
| `"follow"` | A follow request object | Saves a pending follow request for `AUTHOR_SERIAL` |

Any other `type` gets `400`.

**Entry fields:**

| Field | Type | Required | Example | Description |
|---|---|---|---|---|
| `type` | string | Yes | `"entry"` | Must be `"entry"` |
| `id` | string (URL) | Yes | `"http://node-b.example.com/api/authors/333/entries/999"` | The entry's full ID. Must start with its author's `id` followed by `/entries/` |
| `author` | object | Yes | `{"id": "http://node-b.example.com/api/authors/333", ...}` | The author object of whoever wrote it. Must have an `id`, and that author must live on the node sending the request. `displayName`, `profileImage` and `github` are saved so the name shows next to the entry |
| `visibility` | string | Yes | `"PUBLIC"` | `"PUBLIC"`, `"UNLISTED"`, `"FRIENDS"` or `"DELETED"` |
| `contentType` | string | Yes, unless deleting | `"text/plain"` | `"text/plain"`, `"text/markdown"`, `"image/png;base64"`, `"image/jpeg;base64"` or `"application/base64"` |
| `content` | string | No | `"Hello from node B"` | The text, or base64 data for an image. Image content must be valid base64 |
| `title` | string | No | `"My first entry"` | Defaults to empty |
| `description` | string | No | `"A short summary"` | Defaults to empty |
| `published` | string (ISO 8601) | No | `"2026-11-16T10:00:00+00:00"` | When it was first published. Defaults to now |

**Follow request fields:**

| Field | Type | Required | Example | Description |
|---|---|---|---|---|
| `type` | string | Yes | `"follow"` | Must be `"follow"` |
| `actor` | object | Yes | `{"id": "http://node-b.example.com/api/authors/333", ...}` | The author object of who wants to follow. Must have an `id` and live on the sending node |
| `object` | object | Yes | `{"id": "http://localhost:8000/api/authors/222", ...}` | The author object of who they want to follow. Its `id` must be the author this inbox belongs to |
| `summary` | string | No | `"Steph wants to follow Lara"` | Ignored |

**Example 1 — Node B sends a new entry**

Steph (on node B) posts a public entry, and Lara (serial `222`, on this node) follows her.

Request: `POST /api/authors/222/inbox`

```http
Authorization: Basic bm9kZS1iOnNlY3JldA==
Content-Type: application/json
```

```json
{
  "type": "entry",
  "id": "http://node-b.example.com/api/authors/333/entries/999",
  "title": "My first entry",
  "description": "A short summary",
  "contentType": "text/plain",
  "content": "Hello from node B",
  "author": {
    "type": "author",
    "id": "http://node-b.example.com/api/authors/333",
    "host": "http://node-b.example.com/api/",
    "displayName": "Steph",
    "github": "",
    "profileImage": "",
    "web": "http://node-b.example.com/authors/333"
  },
  "published": "2026-11-16T10:00:00+00:00",
  "visibility": "PUBLIC"
}
```

**Response:** `200 OK` with an empty body. The entry now appears in Lara's stream.

**Example 2 — Node B sends an edit**

Node B sends the same entry again with the same `id` and the new `title` and `content`.

**Response:** `200 OK`. This node's copy is overwritten, so the stream shows the latest version.

**Example 3 — Node B sends a delete**

Request: `POST /api/authors/222/inbox`

```json
{
  "type": "entry",
  "id": "http://node-b.example.com/api/authors/333/entries/999",
  "title": "",
  "description": "",
  "contentType": "text/plain",
  "content": "",
  "author": {"type": "author", "id": "http://node-b.example.com/api/authors/333"},
  "visibility": "DELETED"
}
```

**Response:** `200 OK`. The copy is marked deleted and hidden from the stream; the row stays in the database. A deleted entry can't be brought back by a later update. Deleting an entry this node never had is also `200`.

**Example 4 — Node B sends a follow request**

Steph wants to follow Lara.

Request: `POST /api/authors/222/inbox`

```json
{
  "type": "follow",
  "summary": "Steph wants to follow Lara",
  "actor": {
    "type": "author",
    "id": "http://node-b.example.com/api/authors/333",
    "host": "http://node-b.example.com/api/",
    "displayName": "Steph",
    "github": "",
    "profileImage": "",
    "web": "http://node-b.example.com/authors/333"
  },
  "object": {
    "type": "author",
    "id": "http://localhost:8000/api/authors/222",
    "host": "http://localhost:8000/api/",
    "displayName": "Lara",
    "github": "",
    "profileImage": "",
    "web": "http://localhost:8000/authors/222"
  }
}
```

**Response:** `200 OK`. Lara sees the request under Follow requests and approves or denies it like a local one. Sending the same request again is safe and changes nothing.

**Example 5 — Wrong credentials**

Request: `POST /api/authors/222/inbox` with no `Authorization` header, a wrong password, or credentials of a node whose inbound access is disabled.

**Response:** `401 Unauthorized`

**Example 6 — Node B sends an entry written by someone else's author**

Node B sends an entry whose `author.id` is `http://node-c.example.com/api/authors/444`.

**Response:** `400 Bad Request`

```json
{
  "detail": "A node can only send entries written by its own authors."
}
```

**Response fields:**

| Field | Type | Description |
|---|---|---|
| `detail` | string | Only on errors: why the request was refused. A successful request has no body |

**Error responses:**

| Status | Meaning |
|---|---|
| `400 Bad Request` | Unknown `type`, a missing or invalid field, an entry or follow request whose author isn't from the sending node, an entry written by one of this node's own authors, or a follow request whose `object` isn't this inbox's author. `detail` says which |
| `401 Unauthorized` | No credentials, a wrong username or password, or the node's inbound access is disabled |
| `403 Forbidden` | The caller is a logged-in local author, not a node |
| `404 Not Found` | No author on this node has that `AUTHOR_SERIAL` |
| `405 Method Not Allowed` | A method other than POST was used |

**Pagination:** Not paginated. Each request delivers one object.

### User story examples

Lara's serial is `222` on this node. Steph is `http://node-b.example.com/api/authors/333` on node B.

| Story | API calls |
|---|---|
| Follow remote authors | Node B: `POST /api/authors/222/inbox` with a `follow` object -> `200`; Lara has a pending request from Steph |
| Send entries to remote followers and friends | Node B: `POST /api/authors/222/inbox` with an `entry` object -> `200`; the entry is in Lara's stream |
| Re-send edited entries | Node B: `POST /api/authors/222/inbox` with the same entry `id` and new content -> `200`; Lara sees the new version |
| Re-send deleted entries | Node B: `POST /api/authors/222/inbox` with `visibility: "DELETED"` -> `200`; the entry is gone from Lara's stream |
| Push images to other nodes | Node B: `POST /api/authors/222/inbox` with an entry whose `contentType` is `image/png;base64` -> `200`; the image loads from `/api/entries/{ENTRY_FQID}/image` on this node |
| Prevent nodes without valid credentials | `POST /api/authors/222/inbox` with a wrong password -> `401`; nothing is saved |
| Authenticate with HTTP Basic Auth | Same request with the right `Authorization: Basic ...` header -> `200` |
| Disable a node's connection | Admin unticks **Inbound enabled** for node B; its next `POST /api/authors/222/inbox` -> `401` |

# Comments and Likes API

## Endpoints

### Get Comments on an Entry

**Endpoint:** `GET /api/authors/{AUTHOR_SERIAL}/entries/{ENTRY_SERIAL}/comments`

**View:** `entry_comments`

**Description:** Retrieves comments associated with an entry.

**Response:** `200 OK` with a Comments collection.

The collection includes:
- `type`: `"comments"`
- `id`: Collection identifier
- `web`: Web URL for the collection
- `page_number`: Current page number
- `size`: Number of comments per page
- `count`: Total number of comments
- `src`: List of Comment objects on the current page

**Pagination:** Defaults to 5 comments per page. The `page` and `size` query parameters can be used to request a different page and page size.

### Get Likes on an Entry

**Endpoint:** `GET /api/authors/{AUTHOR_SERIAL}/entries/{ENTRY_SERIAL}/likes`

**View:** `entry_likes`

**Description:** Retrieves likes associated with an entry.

**Response:** `200 OK` with a Likes collection.

The collection includes:
- `type`: `"likes"`
- `id`: Collection identifier
- `web`: Web URL for the collection
- `page_number`: Current page number
- `size`: Number of likes per page
- `count`: Total number of likes
- `src`: List of Like objects on the current page

**Pagination:** Defaults to 50 likes per page. The `page` and `size` query parameters can be used to request a different page and page size.

### Get Likes on a Comment

**Endpoint:** `GET /api/authors/{AUTHOR_SERIAL}/commented/{COMMENT_SERIAL}/likes`

**View:** `comment_likes`

**Description:** Retrieves likes associated with a specific comment.

**Response:** `200 OK` with a Likes collection.

**Pagination:** Defaults to 50 likes per page. The `page` and `size` query parameters can be used to request a different page and page size.

### Like a Comment

**Endpoint:** `POST /api/comments/{COMMENT_ID}/likes/`

**View:** `like_comment`

**Description:** Creates a like on a comment.

**Response:** Returns the Like object. Returns `201 Created` for a new like and `200 OK` if the like already exists.
