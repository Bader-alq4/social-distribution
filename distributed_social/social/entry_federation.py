"""
Entry federation: pushing this node's entries (and the images they use) to
remote authors' inboxes, and saving entries other nodes push to us.

Who an entry goes to follows the project's Concepts page:
  public / unlisted -> followers, friends-only -> friends,
  deleted -> the inboxes that already received it.
"""

import base64
import binascii
import re
from urllib.parse import quote, urlsplit

import requests
from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone
from django.db import transaction
from rest_framework import serializers

from .models import (Author, Entry, Comment, Like, EntryRecipient, RemoteNode, ContentType, VisibilityType, HOST_PREFIX, ENTRY_PREFIX, EntryInbox)
from .serializers import EntrySerializer, CommentSerializer, LikeSerializer
from .serializers import AuthorSerializer, EntrySerializer
from .utils import rebuild_fqid
from .visibility import is_local, remote_audience

from . import follows


# (connect, read) seconds to wait for a remote node before giving up so a slow or dead node can't hang the author's request
SEND_TIMEOUT = (3, 5)

# content types that hold base64 image data
IMAGE_TYPES = (ContentType.PNG, ContentType.JPEG)

# Links to images hosted on this node inside markdown, either:
#   full:     http://our-node/api/authors/<author>/entries/<entry>/image
#   relative: /api/authors/<author>/entries/<entry>/image
# The relative form only counts at the start of a link (start of text, or after
# a space, "(", "<" or a quote), so the "/api/..." inside ANOTHER node's URL is
# not mistaken for one of ours. Groups: (author serial, entry serial).
_LOCAL_IMAGE_URL = re.compile(
    r'(?:' + re.escape(HOST_PREFIX) + r'|(?:^|(?<=[\s(<"\']))/)'
    r'api/authors/([^/\s)"\'<>]+)/entries/([^/\s)"\'<>]+)/image'
)

# finds previously sent inboxes for an entry so edits and deletes reach the same inboxes
def get_previous_inboxes(entry):
    """gets the inboxes this entry was sent to before"""

    # find all inboxes recorded for this entry
    return list(
        EntryRecipient.objects.filter(entry=entry)
        .values_list("inbox_url", flat=True)
    )

def resend_edited_entry(entry, send_entry):
    """sends an edited entry to its previous inboxes"""

    # get the inboxes that received this entry before
    inboxes = get_previous_inboxes(entry)

    # send the edited entry to each inbox
    for inbox_url in inboxes:
        send_entry(entry, inbox_url)


def resend_deleted_entry(entry, send_entry):
    """sends a deleted entry to its previous inboxes"""

    # get the inboxes that received this entry before
    inboxes = get_previous_inboxes(entry)

    # notify each inbox that the entry was deleted
    for inbox_url in inboxes:
        send_entry(entry, inbox_url)


# Payloads
def inbox_for(author_fqid):
    """An author's inbox URL from their ID"""
    return author_fqid.rstrip('/') + '/inbox'


def entry_payload(entry):
    """The JSON POSTed to an inbox"""
    author = Author.objects.filter(id=entry.author).first()
    return dict(EntrySerializer(entry, context={'requester': author}).data,
                updated=entry.updated.isoformat())


def deleted_payload(entry):
    """
    Tells a node to hide an entry. Same shape as a normal entry object so other
    teams' inboxes can parse it, but with the text blanked so an inbox that just
    lost access (e.g. public -> friends-only) never receives the new content.
    """
    data = dict(entry_payload(entry))
    data.update(title="", description="", content="", visibility=VisibilityType.DELETED)
    data.pop('comments', None)
    data.pop('likes', None)
    if entry.visibility != VisibilityType.DELETED:
        data['revoked'] = True
    return data


# Remote node lookup
def node_for(url):
    """
    The remote node `url` lives on, if we share with it (outbound enabled), else None.

    A URL belongs to a node when it starts with that node's api_base_url, which
    RemoteNode always stores as ".../api/". If two nodes share a host under
    different path prefixes, the longest (most specific) match wins.
    """
    matches = []
    for node in RemoteNode.objects.filter(outbound_enabled=True):
        if url.startswith(node.api_base_url):
            matches.append(node)
    return max(matches, key=lambda node: len(node.api_base_url), default=None)


# Sending
def post_to_inbox(inbox_url, payload, failed_hosts=None):
    """
    POST payload to one remote inbox with HTTP Basic Auth. 
    Returns True if the remote node accepted it. Never raises, so a down node can't break the author's request
    
    failed_hosts: set shared by one delivery; once a node fails, its other inboxes are skipped
    """
    # only send to nodes we share with (unknown, removed, and disabled nodes give None)
    node = node_for(inbox_url)
    if node is None:
        return False

    # this node already failed during this delivery, don't wait on it again
    if failed_hosts is not None and node.api_base_url in failed_hosts:
        return False
    
    try:
        password = node.get_outbound_password()
    except ImproperlyConfigured:
        # NODE_CREDENTIAL_KEY is missing or changed,the admin has to re-enter the password
        return False
    
    try:
        response = requests.post(
            inbox_url,
            json=payload,
            auth=(node.outbound_username, password),  
            timeout=SEND_TIMEOUT,
            allow_redirects=False,
        )
    except requests.RequestException:
        # connection refused, timeout, bad DNS,
        if failed_hosts is not None:
            failed_hosts.add(node.api_base_url)
        return False

    # any 2xx status means the remote node accepted it
    return 200 <= response.status_code < 300
    
def send_entry_to_inbox(entry, inbox_url, payload=None, failed_hosts=None):
    """
    POST entry to one remote inbox. Returns True if the remote node accepted it.

    Accepted sends are saved in EntryRecipient so edits and deletes reach the
    same inboxes later. Never raises, so a down node can't break the author's request.

    payload:      JSON to send, defaults to the entry itself
    failed_hosts: set shared by one delivery; once a node fails, its other inboxes are skipped
    """
    if payload is None:
        payload = entry_payload(entry)
    if not post_to_inbox(inbox_url, payload, failed_hosts):
        return False

    # remember this inbox so edits and deletes reach it too; get_or_create avoids duplicate rows
    EntryRecipient.objects.get_or_create(entry=entry, inbox_url=inbox_url)
    return True

def fetch_remote_author(author_id):
    """
    A remote author's author object, fetched from their node with HTTP basic auth,
    or None if their node isn't one we share with, or the author can't be reached.
    """
    node = node_for(author_id)
    if node is None:
        return None
    try:
        author_id = validate_author({'id': author_id}, node.api_base_url)
    except RemoteEntryError:
        return None
    
    try:
        password = node.get_outbound_password()
        response = requests.get(
            author_id,
            auth=(node.outbound_username, password),
            headers={"Accept": "application/json"},
            timeout=SEND_TIMEOUT,
            allow_redirects=False,
        )
        if response.status_code in (301, 308):
            # Django's canonical author route has a trailing slash. Retry that
            # exact endpoint without following arbitrary remote redirects.
            response = requests.get(
                author_id + '/', auth=(node.outbound_username, password),
                headers={'Accept': 'application/json'}, timeout=SEND_TIMEOUT,
                allow_redirects=False,
            )
        data = response.json()
    except (ImproperlyConfigured, requests.RequestException, ValueError):
        return None
    
    # it must be a real author object
    if response.status_code != 200:
        return None
    try:
        if validate_author(data, node.api_base_url) != author_id.rstrip('/'):
            return None
    except RemoteEntryError:
        return None
    return data

def fetch_remote_authors():
    """Authors on every node that we share with, as author objects. Nodes are skipped if they can't be reached"""
    authors = []
    for node in RemoteNode.objects.filter(outbound_enabled=True):
        try:
            response = requests.get(
                node.api_base_url + "authors/",
                params={"size": 100},
                auth=(node.outbound_username, node.get_outbound_password()),
                headers={"Accept": "application/json"},
                timeout=SEND_TIMEOUT,
                allow_redirects=False,
            )
            data = response.json()
        except (ImproperlyConfigured, requests.RequestException, ValueError) as error:
            continue
        if response.status_code != 200 or not isinstance(data, dict):
            continue
        for author in data.get("authors", []):
            try:
                validate_author(author, node.api_base_url)
            except RemoteEntryError as error:
                continue
            authors.append(author)
    return authors

def delete_remote_relationship(remote_author, collection, local_author):
    """Remove our side of a relationship through the peer's existing REST API."""
    node = node_for(remote_author)
    if node is None:
        return False
    try:
        response = requests.delete(
            remote_author.rstrip('/') + '/' + collection + '/' + quote(local_author, safe='') + '/',
            auth=(node.outbound_username, node.get_outbound_password()),
            timeout=SEND_TIMEOUT, allow_redirects=False,
        )
        return 200 <= response.status_code < 300 or response.status_code == 404
    except (ImproperlyConfigured, requests.RequestException):
        return False


def notify_relationship_removal(remote_author, collection, local_author):
    """Persist removal intent so an offline peer cannot prevent a local removal."""
    from .models import PendingFollowRemoval
    try:
        validate_author({'id': remote_author})
    except RemoteEntryError:
        return False
    if not is_local(local_author) or is_local(remote_author):
        return False
    pending, _ = PendingFollowRemoval.objects.get_or_create(
        remote_author=remote_author, collection=collection, local_author=local_author)
    if delete_remote_relationship(remote_author, collection, local_author):
        pending.delete()
        return True
    return False


def _deliver(entry, author_ids, failed_hosts):
    """Send entry to each author's inbox, then push the local images it uses. Returns successful sends."""
    payload = entry_payload(entry)  # serialize once, not once per inbox
    sent = 0
    for author_id in author_ids:
        if send_entry_to_inbox(entry, inbox_for(author_id), payload, failed_hosts):
            sent += 1

    # an image goes to someone only if they get this entry AND the image's own
    # visibility allows it, so a friends-only image in a public entry only reaches friends
    receivers = set(author_ids)
    for image in referenced_local_images(entry):
        image_receivers = []
        for a in remote_audience(image):
            if a in receivers:
                image_receivers.append(a)
        sent += _deliver(image, image_receivers, failed_hosts)

    return sent


def deliver_entry(entry):
    """
    Send a new entry (and the local images it uses) to every remote author allowed
    to see it. Call from a view right after the entry is saved.
    """
    return _deliver(entry, remote_audience(entry), failed_hosts=set())

def deliver_comment(comment):
    """
    Send a comment to the remote node hosting the entry it belongs to.
    Local entries do not need federation.
    """
    entry = Entry.objects.filter(pk=comment.entry).first()

    if entry is None or is_local(entry.author):
        return False

    payload = CommentSerializer(comment).data
    return post_to_inbox(inbox_for(entry.author), payload)


def deliver_like(like):
    """
    Send a like to the remote node hosting the entry being liked.
    If the like targets a comment, find that comment's parent entry.
    """
    entry = Entry.objects.filter(pk=like.object).first()

    if entry is None:
        comment = Comment.objects.filter(pk=like.object).first()

        if comment is not None:
            entry = Entry.objects.filter(pk=comment.entry).first()

    if entry is None or is_local(entry.author):
        return False

    payload = LikeSerializer(like).data
    return post_to_inbox(inbox_for(entry.author), payload)


# sends updated entries to everyone allowed to see them now, and sends a DELETED notice to inboxes that lost access
def sync_edited_entry(entry):
    """
    Send an edited entry to everyone allowed to see it now, and send a DELETED
    notice (no content) to inboxes that lost access, e.g. public -> friends-only.

    Also works for deletes: a DELETED entry has no audience, so every previous
    inbox gets the notice.
    """
    # nodes that failed during this sync, so each is only tried once
    failed_hosts = set()

    # inboxes allowed to see the entry after the edit: {inbox url: author id}
    allowed = {inbox_for(author_id): author_id for author_id in remote_audience(entry)}

    # send the new version to everyone allowed
    sent = _deliver(entry, list(allowed.values()), failed_hosts)

    # inboxes that had the entry before but aren't allowed anymore
    revoked = []
    for inbox in get_previous_inboxes(entry):
        if inbox not in allowed:
            revoked.append(inbox)

    # notice telling a node to hide the entry, with no content
    notice = deleted_payload(entry)

    for inbox_url in revoked:
        # only forget the inbox once it confirmed; a failed notice is retried next time
        if send_entry_to_inbox(entry, inbox_url, notice, failed_hosts):
            EntryRecipient.objects.filter(entry=entry, inbox_url=inbox_url).delete()

    return sent


def referenced_local_images(entry):
    """Image entries on this node that a markdown entry links to"""

    # only markdown entries can link to images
    if entry.contentType != ContentType.MARKDOWN:
        return []

    # full IDs of our images linked in the markdown (set skips duplicates)
    image_ids = {
        rebuild_fqid(author_serial, entry_serial)
        for author_serial, entry_serial in _LOCAL_IMAGE_URL.findall(entry.content)
    }

    # keep only real image entries that aren't deleted
    return list(
        Entry.objects.filter(id__in=image_ids, contentType__in=IMAGE_TYPES)
        .exclude(visibility=VisibilityType.DELETED)
    )


# Receiving (called by the inbox endpoint)
class RemoteEntryError(ValueError):
    """An entry pushed by another node was rejected; the message says why"""


def validate_url(value):
    if not isinstance(value, str) or len(value) > 2048:
        raise RemoteEntryError('Expected a URL identifier.')
    try:
        parts = urlsplit(value)
        parts.port
    except ValueError:
        raise RemoteEntryError('Invalid URL identifier.') from None
    if (parts.scheme not in ('http', 'https') or not parts.hostname
            or parts.username is not None or parts.password is not None
            or parts.query or parts.fragment or '\\' in value
            or any(c.isspace() or ord(c) < 32 for c in value)
            or any(p in ('.', '..') for p in parts.path.split('/'))):
        raise RemoteEntryError('Invalid URL identifier.')
    return value.rstrip('/')


def validate_author(author, node_host=None):
    if not isinstance(author, dict):
        raise RemoteEntryError('Expected an author object.')
    author_id = validate_url(author.get('id'))
    prefix = re.escape(node_host.rstrip('/') + '/') if node_host else r'https?://.+/api/'
    if not re.fullmatch(prefix + r'authors/[^/]+', author_id):
        raise RemoteEntryError('The author must belong to the sending node.')
    serializer = AuthorSerializer(data=author, partial=True)
    if not serializer.is_valid():
        raise RemoteEntryError('Invalid author profile.')
    return author_id


def validate_resource(value, author_id, collection):
    value = validate_url(value)
    if not re.fullmatch(re.escape(author_id + '/' + collection + '/') + r'[^/]+', value):
        raise RemoteEntryError('The activity ID must belong to its author.')
    return value


def activity_time(value, default=None):
    if value is None:
        return default
    try:
        return serializers.DateTimeField().run_validation(value)
    except serializers.ValidationError:
        raise RemoteEntryError('Expected an ISO 8601 timestamp.') from None


def import_author(author):
    """Create or refresh the local copy of a remote author's public profile"""

    author_id = validate_author(author)
    if is_local(author_id):
        raise RemoteEntryError('Remote profiles cannot overwrite local authors.')
    # spec author fields mapped to our Author model fields
    profile = {
        "display_name": author.get("displayName") or author["id"],
        "profile_image": author.get("profileImage") or "",
        "github": author.get("github") or "",
    }
    author_id = author["id"].rstrip('/')
    existing = Author.objects.filter(id=author_id).first()

    if existing is None:
        # imported authors can't log in (see AuthorManager.create_imported_author)
        Author.objects.create_imported_author(id=author_id, **profile)
    else:
        # update our copy in case they changed their profile
        for field, value in profile.items():
            setattr(existing, field, value)
        existing.save(update_fields=list(profile))


@transaction.atomic
def store_remote_entry(data, node_host, recipient=None):
    """
    Save an entry another node pushed to us: new, edited, or deleted.
    Returns the saved Entry (None for a delete of an entry we never had).

    The entry keeps its original ID, author and visibility, so visible_to and
    can_view_entry apply to it exactly like a local entry.

    node_host: api_base_url of the node that sent the request; a node may only
    send entries written by its own authors.
    """
    # read the required fields; anything missing becomes one clear error
    try:
        if data.get("type") != "entry":
            raise RemoteEntryError("Only objects with type 'entry' can be stored as entries.")
        author = data["author"]
        author_id = validate_author(author, node_host)
        entry_id = validate_resource(data['id'], author_id, 'entries')
        visibility = data["visibility"]
    except (KeyError, TypeError, AttributeError):
        raise RemoteEntryError("An entry needs an id, an author with an id, and a visibility.")

    # other nodes can't send entries for our own authors
    if is_local(author_id):
        raise RemoteEntryError("Entries by this node's own authors can't be pushed to it.")

    # the entry ID must be under its author's ID
    if not entry_id.startswith(author_id + '/' + ENTRY_PREFIX):
        raise RemoteEntryError("The entry's id must belong to its author.")

    # the author must live on the node that sent it
    if not author_id.startswith(node_host.rstrip('/') + '/'):
        raise RemoteEntryError("A node can only send entries written by its own authors.")

    if visibility not in VisibilityType.values:
        raise RemoteEntryError("Unknown visibility.")

    # our copy of the entry, if we already have one
    existing = Entry.objects.filter(id=entry_id).first()
    updated = activity_time(data.get('updated'))

    if not isinstance(data.get('revoked', False), bool):
        raise RemoteEntryError('revoked must be a boolean.')
    if data.get('revoked') and visibility != VisibilityType.DELETED:
        raise RemoteEntryError('Only a DELETED notice can revoke access.')
    if data.get('revoked') and recipient:
        # A revocation affects this inbox only, and must allow a later regrant.
        if existing is None:
            existing = Entry.objects.create(id=entry_id, author=author_id,
                title='', content='', contentType=ContentType.PLAIN, visibility=VisibilityType.UNLISTED,
                updated=updated or timezone.now())
        EntryInbox.objects.update_or_create(entry=existing, author=recipient, defaults={'revoked': True})
        return existing

    # a delete only hides the entry; the row stays in the database for the admin
    if visibility == VisibilityType.DELETED:
        if existing is None:
            existing = Entry.objects.create(id=entry_id, author=author_id, title='',
                content='', contentType=ContentType.PLAIN, visibility=VisibilityType.DELETED)
        else:
            existing.visibility = VisibilityType.DELETED
            existing.updated = timezone.now()
            existing.save(update_fields=["visibility", "updated"])
        return existing

    # a late update can't bring back an entry that was already deleted
    if existing is not None and existing.visibility == VisibilityType.DELETED:
        return existing

    content_type = data.get("contentType")
    content = data.get("content") or ""

    if any(not isinstance(data.get(field, ''), str) for field in ('title', 'description', 'content', 'contentType')):
        raise RemoteEntryError('Entry text fields must be strings.')

    if content_type not in ContentType.values:
        raise RemoteEntryError("Unknown contentType.")

    # image entries must be valid base64 so our image endpoint can decode them
    if content_type in IMAGE_TYPES:
        try:
            base64.b64decode(content, validate=True)
        except (binascii.Error, ValueError):
            raise RemoteEntryError("Image content must be valid base64.")

    # save the author so their name shows next to the entry
    import_author(author)

    if existing is not None and updated is not None and updated < existing.updated:
        return existing

    # create the entry, or overwrite our copy if it's an edit
    entry, _ = Entry.objects.update_or_create(
        id=entry_id,
        defaults={
            "author": author_id,
            "title": data.get("title") or "",
            "description": data.get("description") or "",
            "contentType": content_type,
            "content": content,
            "visibility": visibility,
            # original publish time, or now if it's missing
            "published": activity_time(data.get('published'), timezone.now()),
            "updated": updated or timezone.now(),
        },
    )
    if recipient:
        EntryInbox.objects.update_or_create(entry=entry, author=recipient, defaults={'revoked': False})
    from .activity_federation import import_previews
    import_previews(data, node_host, entry)
    return entry

@transaction.atomic
def store_follow_request(data, node_host, author_id):
    """
    Saves a follow request another node pushed to author_id's inbox, as a pending follow
    Returns (row, created)
    
    node_host: api_base_url of the node that sent it; a node may only
    send follow request from its own authors.
    """
    try:
        actor = data['actor']
        actor_id = validate_author(actor, node_host)
        object_id = data["object"]["id"].rstrip('/')
    except (KeyError, TypeError, AttributeError):
        raise RemoteEntryError("A follow request needs an actor and an object, each with an id")
    
    if object_id != author_id:
        raise RemoteEntryError("This follow request is for a different author.")
    if not actor_id.startswith(node_host.rstrip('/') + '/'):
        raise RemoteEntryError("A node can only send follow request from its own authors.")
    
    import_author(actor)
    
    from .models import PendingFollowRemoval
    PendingFollowRemoval.objects.filter(remote_author=actor_id, local_author=author_id,
                                       collection='following').delete()
    
    return follows.request_follow(actor_id, author_id)



def _validate_remote_activity(data, node_host, activity_type, id_suffix):
    """Validate the sender and ID of an incoming comment or like."""
    try:
        if data.get("type") != activity_type:
            raise RemoteEntryError(f"Expected activity type '{activity_type}'.")

        activity_id = data["id"].rstrip("/")
        author = data["author"]
        author_id = author["id"].rstrip("/")

    except (KeyError, TypeError, AttributeError):
        raise RemoteEntryError(
            f"A {activity_type} needs an id and an author with an id."
        )

    if not isinstance(author, dict):
        raise RemoteEntryError("The activity author must be an object.")

    if is_local(author_id):
        raise RemoteEntryError("A node cannot send activities for its own authors.")

    if not author_id.startswith(node_host.rstrip("/") + "/"):
        raise RemoteEntryError("A node can only send activities from its own authors.")

    expected_prefix = author_id + "/" + id_suffix + "/"

    if not activity_id.startswith(expected_prefix) or not activity_id[len(expected_prefix):]:
        raise RemoteEntryError("The activity ID must belong to its author.")

    return activity_id, author, author_id


def _validate_local_activity_target(entry_id, author_id):
    """Check that a remote author can interact with a locally hosted entry."""
    entry = Entry.objects.filter(pk=entry_id).first()

    if entry is None or not is_local(entry.author):
        raise RemoteEntryError("The target entry does not exist on this node.")

    if entry.visibility == VisibilityType.DELETED:
        raise RemoteEntryError("Cannot interact with a deleted entry.")

    can_access = (
        entry.visibility in (VisibilityType.PUBLIC, VisibilityType.UNLISTED)
        or (
            entry.visibility == VisibilityType.FRIENDS
            and (
                author_id == entry.author
                or follows.are_friends(author_id, entry.author)
            )
        )
    )

    if not can_access:
        raise RemoteEntryError("The activity author cannot access this entry.")

    return entry


def store_remote_comment(data, node_host):
    """Store a comment received from another node."""
    activity_id, author, author_id = _validate_remote_activity(
        data, node_host, "comment", "commented"
    )

    try:
        entry_id = data["entry"].rstrip("/")
        content_type = data["contentType"]
        content = data["comment"]
    except (KeyError, TypeError, AttributeError):
        raise RemoteEntryError("A comment needs an entry, contentType, and comment.")

    if content_type not in ContentType.values:
        raise RemoteEntryError("Unknown comment contentType.")

    if not isinstance(content, str) or not content.strip():
        raise RemoteEntryError("Comment content is required.")

    _validate_local_activity_target(entry_id, author_id)

    import_author(author)

    comment, created = Comment.objects.get_or_create(
        id=activity_id,
        defaults={
            "author": author_id,
            "entry": entry_id,
            "contentType": content_type,
            "comment": content,
            "published": parse_datetime(str(data.get("published") or "")) or timezone.now(),
        },
    )

    return comment, created


def store_remote_like(data, node_host):
    """Store a like received from another node."""
    activity_id, author, author_id = _validate_remote_activity(
        data, node_host, "like", "liked"
    )

    try:
        object_id = data["object"].rstrip("/")
    except (KeyError, TypeError, AttributeError):
        raise RemoteEntryError("A like needs an object to like.")

    # A like can target either an entry or a comment.
    entry = Entry.objects.filter(pk=object_id).first()

    if entry is None:
        target_comment = Comment.objects.filter(pk=object_id).first()

        if target_comment is None:
            raise RemoteEntryError("The object being liked does not exist.")

        entry_id = target_comment.entry
    else:
        entry_id = entry.id

    _validate_local_activity_target(entry_id, author_id)

    import_author(author)

    like, created = Like.objects.get_or_create(
        id=activity_id,
        defaults={
            "author": author_id,
            "object": object_id,
            "published": parse_datetime(str(data.get("published") or "")) or timezone.now(),
        },
    )

    return like, created
 
