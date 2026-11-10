from django.test import TestCase
from django.db import IntegrityError, transaction

from social.models import Entry, EntryRecipient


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