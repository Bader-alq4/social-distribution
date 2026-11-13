# Entry JSON collections

`EntrySerializer` and `EntryReadSerializer` share the same representation:

- Entry fields: `type`, `id`, `web`, `title`, `description`, `contentType`,
  `content`, `author`, `comments`, `likes`, `published`, `visibility`.
- Comments include `type`, `id`, `web`, `author`, `entry`, `contentType`,
  `comment`, `published`, and their own `likes` collection.
- Likes include `type`, `id`, `author`, `object`, and `published`.

A collection has `type`, `id`, and `web`. When the reader may see its contents,
`page_number`, `size`, `count`, and `src` are included. Embedded collections always
show page 1, newest first, with an ID tiebreaker: five comments and fifty likes,
matching the supplied example. Counts describe the entire collection, not just the
embedded preview. Empty visible collections have count zero and an empty `src`.

These read-only endpoints retrieve subsequent pages:

- `/api/authors/{author}/entries/{entry}/comments?page=2&size=5`
- `/api/authors/{author}/entries/{entry}/likes?page=2&size=50`
- `/api/authors/{author}/commented/{comment}/likes?page=2&size=50`

Collection URLs omit trailing slashes. Serials are treated as strings.
Page and size must be positive integers; the size
is capped at 100. Pages beyond the end return an empty `src` with the actual count.
Collection endpoints enforce access to the parent entry and hide deleted entries.
For serializer use outside a view, pass `context={'request': request}` to include
friends-only collections for an authorized requester; otherwise only their
collection identity metadata is serialized. Public and unlisted previews are
available without a requester.

Original object IDs are preserved. Entry/comment `web` fields link to the entry's
HTML page. Collection `web` fields also use that page, which the protocol permits.
An author's host/web defaults are derived from their original ID; supplied remote
profile context can override those defaults. If no profile is known, existing
nested-author behavior falls back to its ID without making remote API calls.
Likes targeting either an object's API ID or its HTML URL are included, preserving
the original `object` value in each like.

Collections are computed on reads. Posting a serialized entry cannot create or
replace its comments/likes. Relationships remain individual relational rows.
Entry lists batch-load bounded previews and author profiles using database window
queries, so the related-data query count does not grow with public entry count.
