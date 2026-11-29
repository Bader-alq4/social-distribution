"""
Follow, Follower, and Friends

Copyright (c) 2026 All Rights Reserved.
Authors: Tom Y
"""

from .models import Following

def follow_state(follower_id, target_id):
    """'following', 'requested', or None if follower_id hasn't asked to follow target_id"""
    row = Following.objects.filter(follower=follower_id, following=target_id).first()
    if row is None:
        return None
    return "following" if row.accepted else "requested"

def request_follow(follower_id, target_id, accepted=False):
    """
    Create a pending follow request. Returns (row, created)
    accepted=True for remote targets: the spec says the sending node can treat the author as followed without waiting for an answer.
    """
    if follower_id == target_id:
        raise ValueError("Authors can't follow themselves")
    row, created = Following.objects.get_or_create(
        follower=follower_id, following=target_id,
        defaults={"accepted": accepted},
    )
    
    # a follow that counts straight away can make two authors friends, so resend entries
    if created and accepted:
        sync_relationship_entries(follower_id, target_id)
    return row, created

def accept_follower(author_id, follower_id):
    """Approve a follow request. Returns False if none"""
    updated = Following.objects.filter(follower=follower_id, following=author_id).update(accepted=True)
    if updated:
        sync_relationship_entries(author_id, follower_id)
    return updated > 0

def remove_follower(author_id, follower_id):
    """Deny a request or remove a follower. Returns False if none"""
    deleted = Following.objects.filter(follower=follower_id, following=author_id).delete()[0] # .delete() returns something like (1, {...:...})
    if deleted:
        sync_relationship_entries(author_id, follower_id)
    return deleted > 0

def unfollow(follower_id, target_id):
    """Stop following, or cancel a pending request"""
    unfollowed = Following.objects.filter(follower=follower_id, following=target_id).delete()[0]
    if unfollowed:
        sync_relationship_entries(follower_id, target_id)
    return unfollowed > 0


def sync_relationship_entries(*author_ids):
    from .models import Entry
    from .visibility import is_local
    from .entry_federation import sync_edited_entry
    for entry in Entry.objects.filter(author__in=[a for a in author_ids if is_local(a)]):
        sync_edited_entry(entry)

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
