"""
Tests for validating entry creation and editing data.
"""

from django.test import SimpleTestCase

from .serializers import EntryWriteSerializer


class EntryWriteSerializerTests(SimpleTestCase):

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

    def test_missing_title(self):
        """An entry must include a title"""
        del self.valid_data["title"]

        serializer = EntryWriteSerializer(data=self.valid_data)

        self.assertFalse(serializer.is_valid())
        self.assertIn("title", serializer.errors)