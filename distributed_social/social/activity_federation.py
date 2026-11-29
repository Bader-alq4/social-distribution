"""Comment/like delivery using the existing entry inbox protocol."""
from django.db import transaction
from django.utils import timezone

from . import entry_federation as federation
from .comments import _require_entry_access
from .follows import are_friends
from .models import Comment, ContentType, Entry, EntryInbox, Like
from .serializers import CommentSerializer, LikeSerializer
from .visibility import is_local


def parent_entry(activity):
    if isinstance(activity, Comment):
        return Entry.objects.get(id=activity.entry)
    comment = Comment.objects.filter(id=activity.object).first()
    return Entry.objects.get(id=comment.entry if comment else activity.object)


def deliver_activity(activity):
    """Send to the entry's origin; the origin redistributes its updated previews."""
    entry = parent_entry(activity)
    if is_local(entry.author):
        federation.sync_edited_entry(entry)
        return True
    serializer = CommentSerializer if isinstance(activity, Comment) else LikeSerializer
    return federation.post_to_inbox(federation.inbox_for(entry.author), serializer(activity).data)


@transaction.atomic
def store_activity(data, node_host, recipient=None, entry=None):
    """Accept an origin-authenticated activity, or a preview relayed by its entry owner.

    A preview can add missing remote activities, but never change local activities.
    The caller has already authenticated the owner of the containing entry.
    """
    if not isinstance(data, dict) or data.get('type') not in ('comment', 'like'):
        raise federation.RemoteEntryError('Expected a comment or like.')
    relay = entry is not None
    author = data.get('author')
    author_id = federation.validate_author(author, None if relay else node_host)
    kind = data['type']
    activity_id = federation.validate_resource(data.get('id'), author_id,
                                                'commented' if kind == 'comment' else 'liked')
    target = federation.validate_url(data.get('entry' if kind == 'comment' else 'object'))
    comment = Comment.objects.filter(id=target).first() if kind == 'like' else None
    target_entry = Entry.objects.filter(id=comment.entry if comment else target).first()
    if target_entry is None or (relay and target_entry.pk != entry.pk):
        raise federation.RemoteEntryError('Activity target does not belong to this entry.')
    if not relay:
        # Activities normally go to the entry owner's inbox. An entry owner can
        # also relay an activity to a friend who has an active copy of the entry;
        # that inbox must be allowed to merge it and redistribute fresh previews.
        owner_inbox = target_entry.author == recipient and is_local(target_entry.author)
        recipient_copy = EntryInbox.objects.filter(
            entry=target_entry, author=recipient, revoked=False
        ).exists()
        if not owner_inbox and not recipient_copy:
            raise federation.RemoteEntryError('Send activities to the entry owner inbox.')
        if (recipient_copy and target_entry.visibility == 'FRIENDS'
                and author_id != target_entry.author
                and not are_friends(author_id, target_entry.author)):
            raise federation.RemoteEntryError('The activity author cannot access this friends-only entry.')
    if not relay and target_entry.author == recipient:
        try:
            _require_entry_access(author_id, target_entry.id)
        except ValueError as error:
            raise federation.RemoteEntryError(str(error)) from None

    model = Comment if kind == 'comment' else Like
    existing = model.objects.filter(id=activity_id).first()
    if existing is not None:
        existing_target = existing.entry if kind == 'comment' else existing.object
        if existing.author != author_id or existing_target != target:
            raise federation.RemoteEntryError('An activity cannot change its author or target.')
        return existing, False
    if is_local(author_id):
        raise federation.RemoteEntryError('A remote node cannot create activities for local authors.')

    published = federation.activity_time(data.get('published'), timezone.now())
    fields = {'id': activity_id, 'author': author_id, 'published': published}
    if kind == 'comment':
        text = data.get('comment')
        content_type = data.get('contentType', ContentType.PLAIN)
        if not isinstance(text, str) or not text.strip() or content_type not in (ContentType.PLAIN, ContentType.MARKDOWN):
            raise federation.RemoteEntryError('Comments need text/plain or text/markdown content.')
        fields.update(entry=target, comment=text, contentType=content_type)
    else:
        # Retain one like per author and object even if a peer retries with a new ID.
        existing = Like.objects.filter(author=author_id, object=target).first()
        if existing is not None:
            return existing, False
        fields['object'] = target
    federation.import_author(author)
    return model.objects.create(**fields), True


def import_previews(data, node_host, entry):
    """Merge bounded previews; an absent preview must not erase older activities."""
    def merge(collection, kind):
        if not isinstance(collection, dict) or not isinstance(collection.get('src', []), list):
            raise federation.RemoteEntryError('Invalid activity collection.')
        for payload in collection.get('src', []):
            if not isinstance(payload, dict) or payload.get('type') != kind:
                raise federation.RemoteEntryError('Invalid activity collection item.')
            activity, _ = store_activity(payload, node_host, entry=entry)
            if isinstance(activity, Comment) and isinstance(payload.get('likes'), dict):
                merge(payload['likes'], 'like')

    for name in ('comments', 'likes'):
        if name in data:
            merge(data[name], 'comment' if name == 'comments' else 'like')
