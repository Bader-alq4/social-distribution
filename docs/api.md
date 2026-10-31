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