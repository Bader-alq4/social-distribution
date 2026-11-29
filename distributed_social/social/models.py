"""
Copyright (c) 2026 All Rights Reserved.
Authors: Aidan Undheim,
"""

from django.db import models
from django.utils import timezone
from django.contrib.auth.models import AbstractUser
import uuid
from urllib.parse import urlsplit, urlunsplit

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator

from .managers import AuthorManager

# TODO: read this from some kind of node config file
HOST_PREFIX = settings.NODE_HOST 
API_PREFIX = "api/"
ENTRY_PREFIX = "entries/"
AUTHORS_PREFIX = "authors/"
COMMENT_PREFIX = "commented/"
LIKE_PREFIX = "liked/"

# we will use usernames, not IDs, for getting webpages
WEB_URL = HOST_PREFIX + AUTHORS_PREFIX

MAX_URL_LEN = 2048

DISPLAY_NAME_LENGTH = 128


def normalize_node_url(value):
    """Accept a node root or standard API root, retaining deployment prefixes."""
    value = value.strip()
    URLValidator(schemes=['http', 'https'])(value)
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise ValidationError('Enter a valid node URL.') from None
    if parts.username is not None or parts.password is not None or parts.query or parts.fragment:
        raise ValidationError('Node URLs cannot contain credentials, a query, or a fragment.')
    if '\\' in parts.path or any(segment in ('.', '..') for segment in parts.path.split('/')):
        raise ValidationError('Enter a node URL without relative path segments or backslashes.')
    host = parts.hostname.lower()
    if ':' in host:
        host = '[' + host + ']'
    if port is not None and (parts.scheme, port) not in (('https', 443), ('http', 80)):
        host += ':' + str(port)
    path = parts.path.rstrip('/')
    if not path.endswith('/api'):
        path += '/api'
    return urlunsplit((parts.scheme.lower(), host, path + '/', '', ''))


class RemoteNode(models.Model):
    api_base_url = models.URLField(max_length=MAX_URL_LEN, unique=True,
        help_text='Node root or API root, including any deployment path prefix.')
    outbound_username = models.CharField(max_length=150)
    outbound_password_encrypted = models.TextField(blank=True, editable=False)
    inbound_username = models.CharField(max_length=150, unique=True, null=True, blank=True)
    inbound_password_hash = models.CharField(max_length=128, blank=True, editable=False)
    inbound_enabled = models.BooleanField(default=False)
    outbound_enabled = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['api_base_url']

    def __str__(self):
        return self.api_base_url

    def clean(self):
        super().clean()
        self.api_base_url = normalize_node_url(self.api_base_url)
        self.inbound_username = self.inbound_username or None
        errors = {}
        for field in ('inbound_username', 'outbound_username'):
            value = getattr(self, field)
            if value and (':' in value or any(ord(c) < 32 or ord(c) == 127 for c in value)):
                errors[field] = 'Basic Auth usernames cannot contain colons or control characters.'
        if self.outbound_enabled and not self.outbound_password_encrypted:
            errors['outbound_enabled'] = 'Set an outbound password before enabling sharing.'
        if bool(self.inbound_username) != bool(self.inbound_password_hash):
            errors['inbound_username'] = 'Set both an inbound username and password, or leave both unset.'
        if self.inbound_enabled and not (self.inbound_username and self.inbound_password_hash):
            errors['inbound_enabled'] = 'Set inbound credentials before enabling incoming connections.'
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        # Normalization must also apply to ORM callers, before uniqueness checks.
        self.clean()
        self.full_clean()
        return super().save(*args, **kwargs)

    def set_outbound_password(self, password):
        from .node_credentials import encrypt_password
        if not isinstance(password, str) or not password:
            raise ValidationError('The outbound password cannot be empty.')
        self.outbound_password_encrypted = encrypt_password(password)

    def get_outbound_password(self):
        from .node_credentials import decrypt_password
        if not self.outbound_password_encrypted:
            return ''
        return decrypt_password(self.outbound_password_encrypted)

    def set_inbound_password(self, password):
        if not isinstance(password, str) or not password:
            raise ValidationError('The inbound password cannot be empty.')
        self.inbound_password_hash = make_password(password)

    def check_inbound_password(self, password):
        return bool(self.inbound_password_hash) and check_password(password, self.inbound_password_hash)

def _createAuthorFqid():
    """
    Creates an author ID for an author hosted on our node
    """
    return HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + str(uuid.uuid4())

def _createEntryFqid(author_fqid):
    """
    Creates an entry ID for an author hosted on our node
    """
    return author_fqid.rstrip('/') + '/' + ENTRY_PREFIX + str(uuid.uuid4())

def _createCommentFqid(author_fqid):
    """
    Creates an entry ID for an author hosted on our node.
    We will have the ability to just view one comment.
    """
    return author_fqid .rstrip('/') + '/' + COMMENT_PREFIX + str(uuid.uuid4())

def _createLikeFqid(author_fqid):
    """
    Creates an entry ID for an author hosted on our node.
    We will have the ability to just view one comment.
    """
    return author_fqid.rstrip('/') + '/' + LIKE_PREFIX + str(uuid.uuid4())

class ContentType(models.TextChoices):
    MARKDOWN = "text/markdown"
    PLAIN = "text/plain"
    BASE64 = "application/base64"
    PNG = "image/png;base64"
    JPEG = "image/jpeg;base64"

class VisibilityType(models.TextChoices):
    PUBLIC = "PUBLIC", "Public"
    FRIENDS = "FRIENDS", "Friends only"
    UNLISTED = "UNLISTED", "Unlisted"
    DELETED = "DELETED", "Deleted"

class Author(AbstractUser):
    objects = AuthorManager()
    REQUIRED_FIELDS = ['display_name'] # this is for createsuperuser

    id = models.URLField(unique=True, max_length=MAX_URL_LEN, primary_key=True, default=_createAuthorFqid, editable=False)
    display_name = models.CharField(max_length=DISPLAY_NAME_LENGTH)
    description = models.TextField(blank=True)
    profile_image = models.URLField(max_length=MAX_URL_LEN, blank=True)
    github = models.URLField(max_length=MAX_URL_LEN, blank=True)

    # deal with inherited AbstractUser stuff
    first_name = None
    last_name = None
    email = None
    is_active = models.BooleanField(default=False) # accounts are disabled until admin approval
    # username, password are also inherited, but kept as is.

    # override inherited methods
    def get_full_name(self):
        return self.display_name
    def get_short_name(self):
        return self.display_name
    @property
    def serial(self):
        return self.id.split('/')[-1] # the last part of the URL is the serial

class Following(models.Model):
    # The spec says that state should be requesting, accepted or rejected
    # accepted = False is requesting, accepted = True is accepted, and a rejected request will be deleted
    pk = models.CompositePrimaryKey("follower", "following")
    accepted = models.BooleanField(default=False)
    follower = models.URLField(max_length=MAX_URL_LEN)
    following = models.URLField(max_length=MAX_URL_LEN)

    class Meta:
        indexes = [
            models.Index(fields=['following', 'accepted'], name='follow_target_accepted_idx'),
            models.Index(fields=['follower', 'accepted'], name='follow_source_accepted_idx'),
        ]

class PendingFollowRemoval(models.Model):
    remote_author = models.URLField(max_length=MAX_URL_LEN)
    local_author = models.URLField(max_length=MAX_URL_LEN)
    collection = models.CharField(max_length=9, choices=[('followers', 'followers'), ('following', 'following')])

    class Meta:
        constraints = [models.UniqueConstraint(fields=['remote_author', 'local_author', 'collection'],
                                               name='unique_pending_follow_removal')]


class Entry(models.Model):
    author = models.URLField(max_length=MAX_URL_LEN)
    id = models.URLField(primary_key=True, max_length=MAX_URL_LEN, editable=False)
    contentType = models.CharField(max_length=24, choices=ContentType.choices)
    content = models.TextField()
    title = models.TextField()
    description = models.TextField(blank=True)
    published = models.DateTimeField(default=timezone.now)

    # stores when an entry was last modified
    updated = models.DateTimeField(default=timezone.now)
    visibility = models.CharField(max_length=16, choices=VisibilityType.choices, default=VisibilityType.PUBLIC)

    class Meta:
        indexes = [
            models.Index(fields=['author', '-published'], name='entry_author_published_idx'),
            models.Index(fields=['visibility', '-published'], name='entry_public_published_idx'),
        ]

    def save(self, *args, **kwargs):
        if not self.id:
            if not self.author:
                raise ValueError("Entries need an author!")
            self.id = _createEntryFqid(self.author)

        super().save(*args, **kwargs)

# stores inboxes that successfully received an entry
class EntryRecipient(models.Model):
    """track outisde inboxes that have received an entry."""

    # connect each delivery to the entry that was sent
    entry = models.ForeignKey(
        Entry,
        on_delete=models.CASCADE,
        related_name="deliveries"
    )

    # store the remote inbox where the entry was delivered
    inbox_url = models.URLField(max_length=MAX_URL_LEN)

    # record when the entry was first delivered
    sent_at = models.DateTimeField(default=timezone.now)

    class Meta:
        # prevent duplicate records for the same entry and inbox
        constraints = [
            models.UniqueConstraint(
                fields=["entry", "inbox_url"],
                name="unique_entry_delivery"
            )
        ]

class EntryInbox(models.Model):
    """Access granted to a local inbox for a cached remote entry."""

    entry = models.ForeignKey(Entry, on_delete=models.CASCADE, related_name='inboxes')
    author = models.URLField(max_length=MAX_URL_LEN)
    revoked = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['entry', 'author'], name='unique_entry_inbox')]


class Comment(models.Model):
    author = models.URLField(max_length=MAX_URL_LEN)
    entry = models.URLField(max_length=MAX_URL_LEN, db_index=True)
    id = models.URLField(primary_key=True, max_length=MAX_URL_LEN, editable=False)
    contentType = models.CharField(max_length=24, choices=ContentType.choices)
    comment = models.TextField()
    published = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [
            models.Index(fields=['author', '-published'], name='comment_author_published_idx'),
            models.Index(fields=['entry', '-published', '-id'], name='comment_entry_page_idx'),
        ]
    
    def save(self, *args, **kwargs):
        if not self.id:
            if not self.author:
                raise ValueError("Comments need an author!")
            self.id = _createCommentFqid(self.author)

        super().save(*args, **kwargs)

class Like(models.Model):
    id = models.URLField(primary_key=True, max_length=MAX_URL_LEN, editable=False)
    author = models.URLField(max_length=MAX_URL_LEN)
    object = models.URLField(max_length=MAX_URL_LEN, db_index=True)
    published = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [
            models.Index(fields=['author', '-published'], name='like_author_published_idx'),
            models.Index(fields=['object', '-published', '-id'], name='like_object_page_idx'),
        ]

    def save(self, *args, **kwargs):
        if not self.id:
            if not self.author:
                raise ValueError("Likes need an author!")
            self.id = _createLikeFqid(self.author)

        super().save(*args, **kwargs)


class GitHubSyncState(models.Model):
    author = models.OneToOneField(Author, on_delete=models.CASCADE, related_name='github_sync')
    github_username = models.CharField(max_length=39)
    # Signup cutoff used by the last successful snapshot (also validates its ETag).
    baseline_at = models.DateTimeField(null=True, blank=True)
    etag = models.CharField(max_length=512, blank=True)
    last_successful_poll = models.DateTimeField(null=True, blank=True)
    next_poll_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)


class GitHubImportedEvent(models.Model):
    author = models.ForeignKey(Author, on_delete=models.CASCADE, related_name='github_events')
    event_id = models.CharField(max_length=128)
    entry = models.OneToOneField(Entry, null=True, blank=True, on_delete=models.SET_NULL)
    # Legacy records have unknown publication status once their entry is gone.
    was_published = models.BooleanField(null=True, default=None)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['author', 'event_id'], name='unique_author_github_event'),
        ]
