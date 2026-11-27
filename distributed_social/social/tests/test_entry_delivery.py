from django.test import TestCase
from django.urls import reverse

from social.models import Entry, EntryRecipient
from social.entry_federation import get_previous_inboxes, resend_edited_entry, resend_deleted_entry

from unittest.mock import patch
from rest_framework.test import APIClient
from social.models import Author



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


    # previously notified inboxes can be retrieved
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


    # checks that an edited entry is resent to all previously notified inboxes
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

    # checks that a deleted entry is resent to all previously notified inboxes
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

class EntryFederationAPITests(TestCase):

    def setUp(self):
        # create an author and their entry
        self.author = Author.objects.create_user(
            username="Jack",
            password="passpass123",
            is_active=True
        )

        self.entry = Entry.objects.create(
            author=self.author.id,
            title="Original Title",
            contentType="text/plain",
            content="Original content",
            visibility="PUBLIC"
        )

        # log in as the entry's author
        self.client = APIClient()
        self.client.force_authenticate(user=self.author)

        author_serial = self.author.id.rstrip("/").split("/")[-1]
        entry_serial = self.entry.id.rstrip("/").split("/")[-1]

        self.url = f"/api/authors/{author_serial}/entries/{entry_serial}"

    # checks that an API PUT saves the changes and triggers federation once
    @patch("social.views.sync_edited_entry")
    def test_edit_triggers_federation(self, fake_sync):
        # edit the entry through the api
        data = {
            "title": "Updated Title",
            "description": "Updated description",
            "contentType": "text/plain",
            "content": "Updated content",
            "visibility": "PUBLIC"
        }

        response = self.client.put(self.url, data, format="json")

        self.assertEqual(response.status_code, 200)

        # check that federation was triggered once
        fake_sync.assert_called_once()

        # check that the updated entry was passed to federation
        entry = fake_sync.call_args.args[0]

        self.assertEqual(entry.id, self.entry.id)
        self.assertEqual(entry.content, "Updated content")


    # checks that an API DELETE marks the entry DELETED and triggers federation once
    @patch("social.views.sync_edited_entry")
    def test_delete_triggers_federation(self, fake_sync):
        # delete the entry through the api
        response = self.client.delete(self.url)

        self.assertEqual(response.status_code, 204)

        # check that the entry is marked as deleted
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.visibility, "DELETED")

        # check that federation was triggered once
        fake_sync.assert_called_once()

        # check that the deleted entry was passed to federation
        entry = fake_sync.call_args.args[0]

        self.assertEqual(entry.id, self.entry.id)
        self.assertEqual(entry.visibility, "DELETED")


    @patch("social.views.sync_edited_entry")
    def test_browser_edit_triggers_federation(self, fake_sync):
        # log in through django's session authentication
        self.client.force_login(self.author)

        author_serial = self.author.id.rstrip("/").split("/")[-1]
        entry_serial = self.entry.id.rstrip("/").split("/")[-1]

        url = reverse(
            "editentry",
            kwargs={"id": author_serial, "entry_id": entry_serial}
        )

        # edit the entry through the website
        data = {
            "title": "Updated Title",
            "description": "Updated description",
            "contentType": "text/plain",
            "content": "Updated content",
            "visibility": "PUBLIC"
        }

        response = self.client.post(url, data)

        self.assertEqual(response.status_code, 302)

        # check that the edit was saved
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.content, "Updated content")

        # check that federation was triggered
        fake_sync.assert_called_once()


    @patch("social.views.sync_edited_entry")
    def test_browser_delete_triggers_federation(self, fake_sync):
        # log in as the entry's author
        self.client.force_login(self.author)

        author_serial = self.author.id.rstrip("/").split("/")[-1]
        entry_serial = self.entry.id.rstrip("/").split("/")[-1]

        url = reverse(
            "deleteentry",
            kwargs={"id": author_serial, "entry_id": entry_serial}
        )

        # delete the entry through the website
        response = self.client.post(url)

        self.assertEqual(response.status_code, 302)

        # check that the entry is marked as deleted
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.visibility, "DELETED")

        # check that federation was triggered
        fake_sync.assert_called_once()

        # check that the deleted entry was passed to federation
        entry = fake_sync.call_args.args[0]
        self.assertEqual(entry.id, self.entry.id)
        self.assertEqual(entry.visibility, "DELETED")