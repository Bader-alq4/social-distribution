from social.models import VisibilityType, HOST_PREFIX
from django.db.models import Q
from . import follows

# accepts either an Author instance or an already-plain FQID string
def _pk(obj_or_string):
    return obj_or_string.pk if hasattr(obj_or_string, "pk") else obj_or_string


# Check if requester and author are mutual friends
def is_friend(requester, author):
    requester_id = _pk(requester)
    author_id = _pk(author)
    return follows.are_friends(requester_id, author_id)

# Check if requester is a follower of author
def is_follower(requester, author):
    requester_id = _pk(requester)
    author_id = _pk(author)
    return follows.is_following(requester_id, author_id)

# Check if requester can view entry
def can_view_entry(requester, entry, is_admin):

    # Cannot view deleted entries
    if entry.visibility == VisibilityType.DELETED:
        return False

    if entry.inboxes.exists():
        if not entry.inboxes.filter(revoked=False).exists():
            return False
        if entry.visibility == VisibilityType.FRIENDS and not is_admin:
            if not entry.inboxes.filter(author=_pk(requester), revoked=False).exists():
                return False

    # Admins can view all entries
    if is_admin:
        return True

    # Authors can view their own entries
    requester_id = requester.pk if requester is not None else None
    if requester_id is not None and requester_id == entry.author:
        return True
    
    # Public entries are viewable by all
    if entry.visibility == VisibilityType.PUBLIC:
        return True

    # Unlisted entries are viewable by anyone holding the link
    if entry.visibility == VisibilityType.UNLISTED:
        return True

    # Friends only entries are viewable by mutual friends
    if entry.visibility == VisibilityType.FRIENDS:
        
        # check if requester is authenticated
        if requester == None:
            return False
            
        # check if requester is mutual friend
        return is_friend(requester, entry.author)

    return False

# Filter queryset to only include entries visible to requester
def visible_to(queryset, requester, is_admin):

    # hide deleted entries from everyone
    queryset = queryset.exclude(visibility=VisibilityType.DELETED)
    queryset = available_copies(queryset)
    from django.db.models import Exists, OuterRef
    from .models import EntryInbox
    receipts = EntryInbox.objects.filter(entry_id=OuterRef('pk'))
    queryset = queryset.alias(
        received_here=Exists(receipts.filter(author=_pk(requester), revoked=False)),
        receipt_tracked=Exists(receipts),
    )
    if not is_admin:
        queryset = queryset.filter(~Q(visibility=VisibilityType.FRIENDS) | Q(receipt_tracked=False) | Q(received_here=True))

    # admins can see all non-deleted entries
    if is_admin:
        return queryset
        
    # Non authenticated users can only see public entries
    if requester == None:
        return queryset.filter(visibility = VisibilityType.PUBLIC)

    # Get author id of requester
    requester_id = requester.pk

    # IDs of authors the requester follows
    followed_ids = follows.following(requester_id)

    # IDs of authors requester is mutual friends with
    friend_ids = follows.friends(requester_id)

    return queryset.filter(
        Q(visibility = VisibilityType.PUBLIC)
        | Q(author = requester_id)
        | Q(visibility = VisibilityType.UNLISTED, author__in = followed_ids)
        | Q(visibility = VisibilityType.FRIENDS, author__in = friend_ids)
    )

# True if the author ID belongs to an author hosted on this node
def is_local(author_id):
    return isinstance(author_id, str) and author_id.startswith(HOST_PREFIX + 'api/authors/')


def available_copies(queryset):
    """Keep legacy/local rows, but hide remote copies revoked from every inbox."""
    from django.db.models import Exists, OuterRef
    from .models import EntryInbox
    receipts = EntryInbox.objects.filter(entry_id=OuterRef('pk'))
    return queryset.alias(
        has_inboxes=Exists(receipts), has_access=Exists(receipts.filter(revoked=False)),
    ).filter(Q(has_inboxes=False) | Q(has_access=True))

# IDs of every author an entry should be delivered to (same rules as visible_to)
def audience(entry):

    # Public and unlisted entries go to all followers (friends are followers too)
    if entry.visibility in (VisibilityType.PUBLIC, VisibilityType.UNLISTED):
        return list(follows.followers(entry.author))

    # Friends only entries go to mutual friends only
    if entry.visibility == VisibilityType.FRIENDS:
        return list(follows.friends(entry.author))

    # Deleted entries are never delivered as new
    return []

# IDs of authors on other nodes who should receive a copy of entry
def remote_audience(entry):

    # Local authors already read the entry from this node's database
    return [author_id for author_id in audience(entry) if not is_local(author_id)]
