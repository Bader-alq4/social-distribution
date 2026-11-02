from social.models import Entry, Following, VisibilityType
from django.db.models import Q

# accepts either an Author instance or an already-plain FQID string
def _pk(obj_or_string):
    return obj_or_string.pk if hasattr(obj_or_string, "pk") else obj_or_string


# Check if requester and author are mutual friends
def is_friend(requester, author):
    requester_id = _pk(requester)
    author_id = _pk(author)
    return (
        Following.objects.filter(
            follower = requester_id,
            following = author_id,
            accepted = True
        ).exists()
        and
        Following.objects.filter(
            follower = author_id,
            following = requester_id,
            accepted = True
        ).exists()
    )

# Check if requester is a follower of author
def is_follower(requester, author):
    requester_id = _pk(requester)
    author_id = _pk(author)
    return (
        Following.objects.filter(
            follower = requester_id,
            following = author_id,
            accepted = True
        ).exists()
    )

# Check if requester can view entry
def can_view_entry(requester, entry, is_admin):

    # Admins can view all entries
    if is_admin:
        return True

    # Cannot view deleted entries
    if entry.visibility == VisibilityType.DELETED:
        return False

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

    # Admins can view all entries
    if is_admin:
        return queryset

    # Cannot view deleted entries
    queryset = queryset.exclude(visibility = VisibilityType.DELETED)   

    # Non authenticated users can only see public entries
    if requester == None:
        return queryset.filter(visibility = VisibilityType.PUBLIC)

    # Get author id of requester
    requester_id = requester.pk

    # IDs of authors requester is mutual friends with
    followed_ids = Following.objects.filter(    
        follower = requester_id, accepted=True
    ).values_list('following', flat=True)

    # IDs of authors requester is mutual with
    friend_ids = Following.objects.filter(
        follower__in = followed_ids, following = requester_id, accepted=True
    ).values_list('follower', flat=True)

    return queryset.filter(
        Q(visibility = VisibilityType.PUBLIC)
        | Q(author = requester_id)
        | Q(visibility = VisibilityType.UNLISTED, author__in = followed_ids)
        | Q(visibility = VisibilityType.FRIENDS, author__in = friend_ids)
    )