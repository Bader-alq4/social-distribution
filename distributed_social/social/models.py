"""
Copyright (c) 2026 All Rights Reserved.
Authors: Aidan Undheim,
"""

from django.db import models
from django.utils import timezone
from django.contrib.auth.models import AbstractUser
import uuid

from django.conf import settings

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

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['author', 'event_id'], name='unique_author_github_event'),
        ]
