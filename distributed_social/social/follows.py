"""
Follow, Follower, and Friends

Copyright (c) 2026 All Rights Reserved.
Authors: Tom Y
"""

from .models import Following

def request_follow(follower_id, target_id):
    """Create a pending follow request. Returns (row, created)"""
    if follower_id == target_id:
        raise ValueError("Authors can't follow themselves")
    return Following.objects.get_or_create(follower=follower_id, following=target_id)

def accept_follower(author_id, follower_id):
    """Approve a follow request. Returns False if none"""
    updated = Following.objects.filter(follower=follower_id, following=author_id).update(accepted=True)
    return updated > 0

def remove_follower(author_id, follower_id):
    """Deny a request or remove a follower. Returns False if none"""
    deleted = Following.objects.filter(follower=follower_id, following=author_id).delete()[0] # .delete() returns something like (1, {...:...})
    return deleted > 0

def unfollow(follower_id, target_id):
    """Stop following, or cancel a pending request"""
    unfollowed = Following.objects.filter(follower=follower_id, following=target_id).delete()[0]
    return unfollowed > 0

def pending_request(author_id):
    """IDs of authors waiting for author_id to approve them"""
    return Following.objects.filter(following=author_id, accepted=False)