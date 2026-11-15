"""
Follow, Follower, and Friends

Copyright (c) 2026 All Rights Reserved.
Authors: Tom Y
"""

from .models import Following, HOST_PREFIX

def follow_state(follower_id, target_id):
    """'following', 'requested', or None if follower_id hasn't asked to follow target_id"""
    row = Following.objects.filter(follower=follower_id, following=target_id).first()
    if row is None:
        return None
    return "following" if row.accepted else "requested"

def request_follow(follower_id, target_id):
    """
    Create a pending follow request. Returns (row, created)
    Local targets start pending until they approve.
    Remote targets count as followed right away (sending node doesn't have to wait for an answer)"""
    if follower_id == target_id:
        raise ValueError("Authors can't follow themselves")
    return Following.objects.get_or_create(
        follower=follower_id, following=target_id,
        defaults={"accepted": not is_local(target_id)},
    )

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
    """Follow requests waiting for author_id to approve them"""
    return Following.objects.filter(following=author_id, accepted=False)

def followers(author_id):
    """IDs of authors who follow author_id"""
    return Following.objects.filter(following=author_id, accepted=True).values_list("follower", flat=True)

def following(author_id):
    """IDs of authors that author_id follows"""
    return Following.objects.filter(follower=author_id, accepted=True).values_list("following", flat=True)

def is_following(follower_id, target_id):
    """True if follower_id follows target_id"""
    return Following.objects.filter(follower=follower_id, following=target_id, accepted=True).exists()

def are_friends(author_a, author_b):
    """True if the two authors follow each other"""
    return is_following(author_a, author_b) and is_following(author_b, author_a)

def friends(author_id):
    """IDs of authors who follow author_id and are followed back"""
    return following(author_id).filter(following__in=followers(author_id))

def is_local(author_id):
    """True if author_id belongs to this node"""
    return author_id.startswith(HOST_PREFIX)