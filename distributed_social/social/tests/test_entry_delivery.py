from django.test import TestCase
from django.db import IntegrityError, transaction
from social.entry_federation import get_previous_inboxes, resend_edited_entry

from social.models import Entry, EntryRecipient
from social.entry_federation import get_previous_inboxes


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

    def test_entry_can_have_multiple_deliveries(self):
        # record two remote inboxes that received the entry
        EntryRecipient.objects.create(
            entry=self.entry,
            inbox_url="https://node-b.example.com/inbox"
        )

        EntryRecipient.objects.create(
            entry=self.entry,
            inbox_url="https://node-c.example.com/inbox"
        )

        self.assertEqual(
            EntryRecipient.objects.filter(entry=self.entry).count(),
            2
        )

    def test_duplicate_delivery_is_rejected(self):
        inbox = "https://node-b.example.com/inbox"

        EntryRecipient.objects.create(
            entry=self.entry,
            inbox_url=inbox
        )

        # the same entry and inbox cannot be recorded twice
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                EntryRecipient.objects.create(
                    entry=self.entry,
                    inbox_url=inbox
                )

    def test_get_previous_inboxes(self):
        # save two inboxes that received this entry
        EntryRecipient.objects.create(
            entry=self.entry,
            inbox_url="https://node-b.example.com/inbox"
        )

        EntryRecipient.objects.create(
            entry=self.entry,
            inbox_url="https://node-c.example.com/inbox"
        )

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
        EntryRecipient.objects.create(
            entry=self.entry,
            inbox_url="https://node-b.example.com/inbox"
        )

        EntryRecipient.objects.create(
            entry=self.entry,
            inbox_url="https://node-c.example.com/inbox"
        )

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