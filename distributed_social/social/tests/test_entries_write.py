"""
Tests for validating entry creation and editing data.
"""

from django.test import TestCase
from rest_framework.test import APIClient
import base64
from social.models import Author, Entry
from social.serializers import EntryWriteSerializer

class EntryWriteSerializerTests(TestCase):

    def setUp(self):
        # valid entry data used as the starting point for each test
        self.valid_data = {
            "title": "My First Post",
            "description": "Introduction",
            "contentType": "text/plain",
            "content": "Hello everyone!",
            "visibility": "PUBLIC",
        }

    def test_valid_entry(self):
        """A correctly formatted entry should pass validation"""
        serializer = EntryWriteSerializer(data=self.valid_data)

        self.assertTrue(serializer.is_valid())

    def test_empty_content(self):
        """Entries containing only whitespace should be rejected"""
        self.valid_data["content"] = "   "

        serializer = EntryWriteSerializer(data=self.valid_data)

        self.assertFalse(serializer.is_valid())
        self.assertIn("content", serializer.errors)

    def test_deleted_visibility(self):
        """Entries cannot be created with DELETED visibility"""
        self.valid_data["visibility"] = "DELETED"

        serializer = EntryWriteSerializer(data=self.valid_data)

        self.assertFalse(serializer.is_valid())
        self.assertIn("visibility", serializer.errors)


class EntryCreateAPITests(TestCase):

    def setUp(self):
        # create an author to make requests as
        self.author = Author.objects.create_user(
            username="Jamal",
            password="pass123",
            is_active=True
        )

        self.client = APIClient()
        self.client.force_authenticate(user=self.author)

        # The API URL uses the final part of the author's full ID.
        self.author_serial = self.author.id.rstrip("/").split("/")[-1]
        self.url = f"/api/authors/{self.author_serial}/entries/"

    def test_author_can_create_image_entry(self):
        # a PNG sent as base64 is stored as an image entry and served back as raw bytes
        image_bytes = b"fake-png-bytes"
        data = {
            "title": "My Picture",
            "description": "Testing image entries",
            "contentType": "image/png;base64",
            "content": base64.b64encode(image_bytes).decode(),
            "visibility": "PUBLIC"
        }

        response = self.client.post(self.url, data, format="json")

        self.assertEqual(response.status_code, 201)

        entry = Entry.objects.first()
        self.assertEqual(entry.contentType, "image/png;base64")

        entry_serial = entry.id.rstrip("/").split("/")[-1]
        image_response = self.client.get(f"{self.url}{entry_serial}/image")
        self.assertEqual(image_response.status_code, 200)
        self.assertEqual(image_response.content, image_bytes)

    def test_invalid_base64_image_is_rejected(self):
        response = self.client.post(self.url, {
            "title": "Broken Picture",
            "contentType": "image/png;base64",
            "content": "not-base64!!",
            "visibility": "PUBLIC"
        }, format="json")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(Entry.objects.count(), 0)


    def test_author_can_create_entry(self):
        data = {
            "title": "My First Post",
            "description": "Testing entry creation",
            "contentType": "text/plain",
            "content": "Hello, World",
            "visibility": "PUBLIC"
        }

        response = self.client.post(self.url, data, format="json")

        self.assertEqual(response.status_code, 201)
        self.assertEqual(Entry.objects.count(), 1)

        entry = Entry.objects.first()
        self.assertEqual(entry.title, "My First Post")
        self.assertEqual(entry.content, "Hello, World")
        self.assertEqual(entry.author, self.author.id)

    def test_unauthenticated_user_cannot_create_entry(self):
        # remove authentication to simulate a user who isn't logged in
        self.client.force_authenticate(user=None)

        response = self.client.post(self.url, {
            "title": "Unauthorized Post",
            "contentType": "text/plain",
            "content": "This should not be created.",
            "visibility": "PUBLIC"
        }, format="json")

        self.assertIn(response.status_code, [401, 403])
        self.assertEqual(Entry.objects.count(), 0)


    def test_author_cannot_create_entry_for_another_author(self):
        # create another author but keep Jamal authenticated
        other_author = Author.objects.create_user(
            username="Justin",
            password="testpassword123",
            is_active=True
        )

        other_serial = other_author.id.rstrip("/").split("/")[-1]
        other_url = f"/api/authors/{other_serial}/entries/"

        response = self.client.post(other_url, {
            "title": "Fake Post",
            "contentType": "text/plain",
            "content": "Pretending to be Jamal.",
            "visibility": "PUBLIC"
        }, format="json")

        self.assertEqual(response.status_code, 403)
        self.assertEqual(Entry.objects.count(), 0)

    def test_author_can_create_markdown_entry(self):
        data = {
            "title": "My CommonMark Post",
            "description": "Testing CommonMark",
            "contentType": "text/markdown",
            "content": "# Hello\n\nThis is **bold** and *italic*.",
            "visibility": "PUBLIC"
        }

        response = self.client.post(self.url, data, format="json")

        self.assertEqual(response.status_code, 201)

        entry = Entry.objects.first()

        self.assertEqual(entry.contentType, "text/markdown")
        self.assertEqual(entry.content, data["content"])
        self.assertEqual(entry.author, self.author.id)

    def test_author_can_create_markdown_entry_with_image_link(self):
        data = {
            "title": "Image Link Post",
            "description": "Testing an image link",
            "contentType": "text/markdown",
            "content": "![Python Logo](https://www.python.org/static/img/python-logo.png)",
            "visibility": "PUBLIC"
        }

        response = self.client.post(self.url, data, format="json")

        self.assertEqual(response.status_code, 201)

        entry = Entry.objects.first()

        self.assertEqual(entry.contentType, "text/markdown")
        self.assertEqual(entry.content, data["content"])



class EntryUpdateAPITests(TestCase):

    def setUp(self):
        # create an author and an entry that belongs to them
        self.author = Author.objects.create_user(
            username="Jack",
            password="passpass123",
            is_active=True
        )

        self.entry = Entry.objects.create(
            author=self.author.id,
            title="Original Title",
            description="Original description",
            contentType="text/plain",
            content="Original content",
            visibility="PUBLIC"
        )

        self.client = APIClient()
        self.client.force_authenticate(user=self.author)

        author_serial = self.author.id.rstrip("/").split("/")[-1]
        entry_serial = self.entry.id.rstrip("/").split("/")[-1]

        self.url = f"/api/authors/{author_serial}/entries/{entry_serial}"

    def test_author_can_update_own_entry(self):
        data = {
            "title": "Updated Title",
            "description": "Updated description",
            "contentType": "text/plain",
            "content": "Updated content",
            "visibility": "PUBLIC"
        }

        original_id = self.entry.id
        original_published = self.entry.published

        response = self.client.put(self.url, data, format="json")

        self.assertEqual(response.status_code, 200)

        # reload the entry to check what was saved in the database
        self.entry.refresh_from_db()

        self.assertEqual(self.entry.id, original_id)
        self.assertEqual(self.entry.published, original_published)
        self.assertEqual(self.entry.title, "Updated Title")
        self.assertEqual(self.entry.content, "Updated content")
        self.assertEqual(self.entry.author, self.author.id)
        self.assertEqual(Entry.objects.count(), 1)


    def test_author_cannot_update_another_authors_entry(self):
        # create another author and give them a separate entry
        other_author = Author.objects.create_user(
            username="Justin",
            password="pass123",
            is_active=True
        )

        other_entry = Entry.objects.create(
            author=other_author.id,
            title="Justin's Post",
            description="Original description",
            contentType="text/plain",
            content="Original content",
            visibility="PUBLIC"
        )

        author_serial = other_author.id.rstrip("/").split("/")[-1]
        entry_serial = other_entry.id.rstrip("/").split("/")[-1]
        url = f"/api/authors/{author_serial}/entries/{entry_serial}"

        # Jack is still logged in so he cannot edit Justin's entry
        response = self.client.put(url, {
            "title": "Changed Title",
            "description": "Changed description",
            "contentType": "text/plain",
            "content": "Changed content",
            "visibility": "PUBLIC"
        }, format="json")

        self.assertEqual(response.status_code, 403)

        other_entry.refresh_from_db()
        self.assertEqual(other_entry.title, "Justin's Post")

    def test_unauthenticated_user_cannot_update_entry(self):
        # simulate a user who isn't logged in
        self.client.force_authenticate(user=None)

        response = self.client.put(self.url, {
            "title": "Changed Title",
            "description": "Changed description",
            "contentType": "text/plain",
            "content": "Changed content",
            "visibility": "PUBLIC"
        }, format="json")

        self.assertIn(response.status_code, [401, 403])

        self.entry.refresh_from_db()
        self.assertEqual(self.entry.title, "Original Title")

class EntryDeleteAPITests(TestCase):

    def setUp(self):
        # create an author and an entry that belongs to them
        self.author = Author.objects.create_user(
            username="Jack",
            password="passpass123",
            is_active=True
        )

        self.entry = Entry.objects.create(
            author=self.author.id,
            title="My Post",
            description="Test description",
            contentType="text/plain",
            content="Hello everyone!",
            visibility="PUBLIC"
        )

        self.client = APIClient()
        self.client.force_authenticate(user=self.author)

        author_serial = self.author.id.rstrip("/").split("/")[-1]
        entry_serial = self.entry.id.rstrip("/").split("/")[-1]

        self.url = f"/api/authors/{author_serial}/entries/{entry_serial}"

    def test_author_can_delete_own_entry(self):
        response = self.client.delete(self.url)

        self.assertEqual(response.status_code, 204)

        # the entry should still exist but be marked as deleted
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.visibility, "DELETED")
        self.assertEqual(Entry.objects.count(), 1)

    def test_other_author_cannot_edit_entry(self):
        # create another author who does not own the entry
        other_author = Author.objects.create_user(
            username="Bob",
            password="passpass123",
            is_active=True
        )

        # log in as Bob
        self.client.force_authenticate(user=other_author)

        # Bob tries to edit Jack's entry
        response = self.client.put(
            self.url,
            {
                "title": "Changed Title",
                "contentType": "text/plain",
                "content": "Changed content",
                "visibility": "PUBLIC"
            },
            format="json"
        )

        # Bob should not be allowed to edit the entry
        self.assertEqual(response.status_code, 403)

    def test_other_author_cannot_delete_entry(self):
        # create another author who does not own Jack's entry
        other_author = Author.objects.create_user(
            username="Charlie",
            password="passpass123",
            is_active=True
        )

        # authenticate as Charlie
        self.client.force_authenticate(user=other_author)

        # charlie tries to delete jack's entry
        response = self.client.delete(self.url)

        # charlie should not be allowed to delete it
        self.assertEqual(response.status_code, 403)

    def test_cannot_edit_deleted_entry(self):
        # mark Jacks entry as deleted
        self.entry.visibility = "DELETED"
        self.entry.save()

        # Jack tries to edit the deleted entry
        response = self.client.put(
            self.url,
            {
                "title": "Updated Post",
                "contentType": "text/plain",
                "content": "Updated content",
                "visibility": "PUBLIC"
            },
            format="json"
        )

        # a deleted entry should not be editable
        self.assertEqual(response.status_code, 404)

        # make sure the entry is still deleted in the database
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.visibility, "DELETED")
