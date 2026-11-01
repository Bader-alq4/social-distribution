'''
Create comments, like comments, and retrieve comments 

Copyright (c) 2026 All Rights Reserved.
Authors: Samantha Anders,
'''

from .models import Comment, Like, Following, Author, Entry

def are_friends(author1_id, author2_id):
    """Return True if both authors have accepted follow relationships."""
    first_follows_second = Following.objects.filter(
        follower=author1_id,
        following=author2_id,
        accepted=True
    ).exists()

    second_follows_first = Following.objects.filter(
        follower=author2_id,
        following=author1_id,
        accepted=True
    ).exists()

    return first_follows_second and second_follows_first

def create_comment(author_id, entry_id, content, content_type="text/plain"):
    "leave a comment on someone's post"
    return Comment.objects.create(author=author_id, entry=entry_id, comment = content, contentType=content_type)


def like_comment(author_id, comment_id):
    "leave a like on someone's comment. Returns: (row, created)"
    try:
        comment = Comment.objects.get(id=comment_id)
    except Comment.DoesNotExist:
        raise Comment.DoesNotExist("This comment does not exist.")

    if comment.author == author_id:
        raise ValueError("Authors can't like their own comment.")

    return Like.objects.get_or_create(
        author=author_id,
        object=comment.id
    )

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

   

    




