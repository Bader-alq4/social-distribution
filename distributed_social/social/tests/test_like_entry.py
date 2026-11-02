from django.test import TestCase
from django.urls import reverse

from social.models import Author, Entry, Like, Following


class EntryLikesAPITests(TestCase):

    def setUp(self):
        # Create two authors
        self.alice = Author.objects.create_user(
            username="alice",
            password="password123",
            id="http://localhost:8000/api/authors/alice",
            is_active=True
        )
        self.bob = Author.objects.create_user(
            username="bob",
            password="password123",
            id="http://localhost:8000/api/authors/bob",
            is_active=True
        )

        # Create a public entry belonging to Bob
        self.entry = Entry.objects.create(
            id="http://localhost:8000/api/authors/bob/entries/1",
            author=self.bob.id,
            title="Test entry",
            content="Hello!",
            contentType="text/plain",
            visibility="PUBLIC"
        )

        self.url = reverse(
            "entry_likes",
            kwargs={"id": "bob", "entry_serial": "1"}
        )

        # Create a like from Alice
        self.like = Like.objects.create(
            author=self.alice.id,
            object=self.entry.id
        )

    def test_get_likes_on_public_entry(self):
        """A user can retrieve likes on a public entry."""
        self.client.force_login(self.alice)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["type"], "likes")
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(len(response.data["src"]), 1)

    def test_get_likes_on_friends_only_entry(self):
        """A friend can retrieve likes on a friends-only entry."""
        self.entry.visibility = "FRIENDS"
        self.entry.save()

        Following.objects.create(
            follower=self.alice.id,
            following=self.bob.id,
            accepted=True
        )
        Following.objects.create(
            follower=self.bob.id,
            following=self.alice.id,
            accepted=True
        )

        self.client.force_login(self.alice)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

    def test_cannot_get_likes_on_friends_only_entry_if_not_friends(self):
        """A non-friend cannot retrieve likes on a friends-only entry."""
        self.entry.visibility = "FRIENDS"
        self.entry.save()

        self.client.force_login(self.alice)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 404)

    def test_cannot_get_likes_on_deleted_entry(self):
        """Likes on deleted entries cannot be retrieved."""
        self.entry.visibility = "DELETED"
        self.entry.save()

        self.client.force_login(self.alice)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 404)