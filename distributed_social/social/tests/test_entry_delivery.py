from django.test import TestCase

from social.models import Entry, EntryRecipient
from social.entry_federation import get_previous_inboxes, resend_edited_entry, resend_deleted_entry



class EntryRecipientTests(TestCase):

    def setUp(self):
        # create an entry to track deliveries for
        self.entry = Entry.objects.create(
            author="http://localhost:8000/api/authors/alice",
            title="My First Post",
            contentType="text/plain",
            content="Hello everyone!",
            visibility="PUBLIC"
        )


    def test_get_previous_inboxes(self):
        # save two inboxes that received this entry
        EntryRecipient.objects.create(entry=self.entry, inbox_url="https://node-b.example.com/inbox")

        EntryRecipient.objects.create(entry=self.entry, inbox_url="https://node-c.example.com/inbox")

        # get the saved inboxes
        inboxes = get_previous_inboxes(self.entry)

        self.assertCountEqual(
            inboxes,
            [
                "https://node-b.example.com/inbox",
                "https://node-c.example.com/inbox"
            ]
        )


    def test_resend_edited_entry(self):
        # save two inboxes that previously received the entry
        EntryRecipient.objects.create(entry=self.entry, inbox_url="https://node-b.example.com/inbox")

        EntryRecipient.objects.create(entry=self.entry, inbox_url="https://node-c.example.com/inbox")

        sent_to = []

        # fake sender that records which inboxes were contacted
        def fake_send(entry, inbox_url):
            sent_to.append(inbox_url)

        resend_edited_entry(self.entry, fake_send)

        self.assertCountEqual(
            sent_to,
            [
                "https://node-b.example.com/inbox",
                "https://node-c.example.com/inbox"
            ]
        )

    def test_resend_deleted_entry(self):
        # save two inboxes that received the entry before
        EntryRecipient.objects.create(entry=self.entry, inbox_url="https://node-b.example.com/inbox")

        EntryRecipient.objects.create(entry=self.entry, inbox_url="https://node-c.example.com/inbox")

        # mark the entry as deleted
        self.entry.visibility = "DELETED"
        self.entry.save()

        sent_to = []

        # fake sender that records which inboxes were contacted
        def fake_send(entry, inbox_url):
            sent_to.append(inbox_url)

        resend_deleted_entry(self.entry, fake_send)

        # check that both inboxes were contacted
        self.assertCountEqual(
            sent_to,
            [
                "https://node-b.example.com/inbox",
                "https://node-c.example.com/inbox"
            ]
        )