from .models import EntryRecipient, VisibilityType
from .serializers import EntrySerializer
import requests

def get_previous_inboxes(entry):
    """gets the inboxes this entry was sent to before"""

    # find all inboxes recorded for this entry
    return list(
        EntryRecipient.objects.filter(entry=entry)
        .values_list("inbox_url", flat=True)
    )

def resend_edited_entry(entry, send_entry):
    """sends an edited entry to its previous inboxes"""

    # get the inboxes that received this entry before
    inboxes = get_previous_inboxes(entry)

    # send the edited entry to each inbox
    for inbox_url in inboxes:
        send_entry(entry, inbox_url)


def resend_deleted_entry(entry, send_entry):
    """sends a deleted entry to its previous inboxes"""

    # get the inboxes that received this entry before
    inboxes = get_previous_inboxes(entry)

    # notify each inbox that the entry was deleted
    for inbox_url in inboxes:
        send_entry(entry, inbox_url)

def inbox_for(author_fqid):
    """An author's inbox URL from their ID: """
    return author_fqid.rstrip('/') + '/inbox'

def entry_payload(entry):
    """The JSON sent to an inbox"""
    return EntrySerializer(entry).data

def deleted_payload(entry):
    """Tells a node to hide an entry, without sending its content again"""
    return {
        "type": "entry",
        "id": entry.id,
        "author": {"id": entry.author},
        "visibility": VisibilityType.DELETED,
    }

