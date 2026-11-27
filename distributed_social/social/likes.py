'''
Like entries

Copyright (c) 2026 All Rights Reserved.
Authors: Samantha Anders,
'''

from .models import Like, Following, Author, Entry
from .follows import are_friends


def like_entry(author_id, entry_id):
    """Like an entry the author is allowed to access."""
    try:
        entry = Entry.objects.get(id=entry_id)
    except Entry.DoesNotExist:
        raise Entry.DoesNotExist("This entry does not exist.")

    # Check if the user can access this entry
    can_access = (
        entry.visibility in ["PUBLIC", "UNLISTED"]
        or (
            entry.visibility == "FRIENDS"
            and (
                are_friends(author_id, entry.author)
                or author_id == entry.author
            )
        )
    )

    if not can_access:
        raise ValueError("You cannot like an entry you cannot access.")

    from .comments import _require_entry_access
    _require_entry_access(author_id, entry_id)
    like, created = Like.objects.get_or_create(
        author=author_id,
        object=entry.id
    )
    if created:
        from .activity_federation import deliver_activity
        deliver_activity(like)
    return like, created

def get_likes(user_id, entry_id):
    "retrieve all likes on an entry"

    try: 
        entry = Entry.objects.get(id=entry_id)
    except Entry.DoesNotExist:
        raise ValueError("this entry does not exist")

    author_id = entry.author

    # if entry is deleted, or entry is friends only and user is not friends with author/is not the author themselves, you can't access likes on this entry
    if entry.visibility == "PUBLIC" or entry.visibility == "UNLISTED" or (entry.visibility == "FRIENDS" and (are_friends(user_id, entry.author) or user_id == author_id)):
        return Like.objects.filter(object=entry.id).order_by("-published")
    else: 
        raise ValueError("you can't access likes on this entry")

   

    




