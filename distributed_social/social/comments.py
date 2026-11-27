'''
Create comments, like comments, and retrieve comments 

Copyright (c) 2026 All Rights Reserved.
Authors: Samantha Anders,
'''

from .models import Comment, Like, Following, Author, Entry
from .follows import are_friends

def _require_entry_access(author_id, entry_id):
    """Check the parent entry before creating any interaction."""
    try:
        entry = Entry.objects.get(pk=entry_id)
    except Entry.DoesNotExist:
        raise ValueError("Entry not found.")
    from .visibility import available_copies
    if (entry.visibility == 'FRIENDS' and entry.inboxes.exists()
            and not entry.inboxes.filter(author=author_id, revoked=False).exists()):
        raise ValueError('Entry not found.')
    if not available_copies(Entry.objects.filter(pk=entry_id)).exists() or not (
        entry.visibility in ("PUBLIC", "UNLISTED")
        or (entry.visibility == "FRIENDS" and (
            author_id == entry.author or are_friends(author_id, entry.author)
        ))
    ):
        raise ValueError("Entry not found.")

def create_comment(author_id, entry_id, content, content_type="text/plain"):
    "leave a comment on someone's post"
    _require_entry_access(author_id, entry_id)
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Comment content is required.")
    comment = Comment.objects.create(author=author_id, entry=entry_id, comment = content, contentType=content_type)
    from .activity_federation import deliver_activity
    deliver_activity(comment)
    return comment


def like_comment(author_id, comment_id):
    "leave a like on someone's comment. Returns: (row, created)"
    try:
        comment = Comment.objects.get(id=comment_id)
    except Comment.DoesNotExist:
        raise Comment.DoesNotExist("This comment does not exist.")

    _require_entry_access(author_id, comment.entry)
    like, created = Like.objects.get_or_create(
        author=author_id,
        object=comment.id
    )
    if created:
        from .activity_federation import deliver_activity
        deliver_activity(like)
    return like, created

def get_comments(user_id, entry_id):
    "retrieve all comments on an entry if you are friends with the author"

    try: 
        entry = Entry.objects.get(id=entry_id)
    except Entry.DoesNotExist:
        raise ValueError("this entry does not exist")

    author_id = entry.author

    # if entry is deleted, or entry is friends only and user is not friends with author/is not the author themselves, you can't access comments on this entry
    if entry.visibility == "PUBLIC" or entry.visibility == "UNLISTED" or (entry.visibility == "FRIENDS" and (are_friends(user_id, entry.author) or user_id == author_id)):
        return Comment.objects.filter(entry=entry_id).order_by("-published")
    else: 
        raise ValueError("you can't access comments on this entry")

   

    




