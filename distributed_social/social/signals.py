"""Clean up URL relationships that Django cannot cascade as foreign keys."""
from django.db.models import Q
from django.db.models.signals import pre_delete
from django.dispatch import receiver

from .entry_collections import web_url
from .models import Author, Comment, Entry, Following, Like


@receiver(pre_delete, sender=Author)
def delete_author_content(sender, instance, using, **kwargs):
    """Hard-delete authored content and interactions with that content.

    pre_delete also runs for queryset/admin bulk deletion, inside Django's
    deletion transaction. Existing FK cascades remove deliveries and sync state.
    """
    entries = Entry.objects.using(using).filter(author=instance.pk)
    comments = Comment.objects.using(using).filter(
        Q(author=instance.pk) | Q(entry__in=entries.values('id'))
    )
    # Likes may address API IDs or their public web URL aliases.
    targets = list(entries.values_list('id', flat=True))
    targets.extend(comments.values_list('id', flat=True))
    targets.extend([web_url(target) for target in targets])
    Like.objects.using(using).filter(Q(author=instance.pk) | Q(object__in=targets)).delete()
    comments.delete()
    entries.delete()
    Following.objects.using(using).filter(
        Q(follower=instance.pk) | Q(following=instance.pk)
    ).delete()
