import json

from urllib.parse import quote

from django.test import TestCase
from rest_framework.renderers import JSONRenderer

from .models import Author, Comment, Entry, Following, Like
from .serializers import (
    AuthorSerializer, CommentSerializer, EntrySerializer, FollowingSerializer,
    LikeSerializer,
)


class SocialSerializerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.author = Author.objects.create_user(
            id="https://local.example/api/authors/alice",
            username="alice", display_name="Alice", password="test-password",
        )

    def test_local_author_is_nested_and_private_fields_are_omitted(self):
        like = Like(author=self.author.pk, object="https://remote.example/entries/1")
        data = LikeSerializer(like).data
        self.assertEqual(data["author"]["display_name"], "Alice")
        self.assertEqual(data["author"]["id"], self.author.pk)
        for name in ("password", "is_staff", "is_superuser", "is_active"):
            self.assertNotIn(name, data["author"])

    def test_models_round_trip_through_json(self):
        examples = (
            (EntrySerializer, Entry, {"contentType": "text/plain", "content": "Hello",
                                     "title": "Title", "visibility": "PUBLIC"}),
            (CommentSerializer, Comment, {"contentType": "text/plain", "comment": "Hello",
                                         "entry": "https://remote.example/entries/1"}),
            (LikeSerializer, Like, {"object": "https://remote.example/entries/1"}),
        )
        for serializer_class, model, values in examples:
            with self.subTest(model=model.__name__):
                instance = model.objects.create(
                    id=f"https://local.example/api/authors/alice/{model.__name__.lower()}/1",
                    author=self.author.pk, **values,
                )
                payload = json.loads(JSONRenderer().render(serializer_class(instance).data))
                instance.delete()
                serializer = serializer_class(data=payload)
                serializer.is_valid(raise_exception=True)
                restored = serializer.save()
                self.assertEqual(restored.pk, payload["id"])
                self.assertEqual(restored.author, self.author.pk)
                self.assertEqual(Author.objects.count(), 1)

    def test_remote_follow_endpoints_are_nested_without_creating_accounts(self):
        remote = "https://remote.example/api/authors/bob"
        serializer = FollowingSerializer(data={
            "follower": {"id": remote, "display_name": "Bob"},
            "following": {"id": self.author.pk}, "accepted": False,
        })
        serializer.is_valid(raise_exception=True)
        follow = serializer.save()
        data = FollowingSerializer(follow, context={"authors": {
            remote: {"display_name": "Bob", "password": "never expose this"},
        }}).data
        self.assertEqual(data["follower"], {"id": remote, "display_name": "Bob"})
        self.assertEqual(Author.objects.count(), 1)
        self.assertEqual(FollowingSerializer(follow).data["follower"], {"id": remote})

    def test_invalid_nested_author_is_rejected(self):
        for author in ("https://remote.example/authors/bob", {}, {"id": "invalid"}):
            serializer = LikeSerializer(data={
                "author": author, "object": "https://remote.example/entries/1",
            })
            self.assertFalse(serializer.is_valid())
            self.assertIn("author", serializer.errors)

    def test_author_import_has_unusable_password_and_remains_inactive(self):
        serializer = AuthorSerializer(data={"username": "bob", "display_name": "Bob"})
        serializer.is_valid(raise_exception=True)
        author = serializer.save()
        self.assertFalse(author.has_usable_password())
        self.assertFalse(author.is_active)

# References: 
# https://docs.python.org/3/library/urllib.parse.html
# https://8gwifi.org/tutorials/python-functions/urllib_parse_quote.jsp
class FollowingTests(TestCase):
    def setUp(self):
        self.greg = Author.objects.create_user(
            "greg", "pw", display_name="Greg", is_active=True)
        self.lara = Author.objects.create_user(
            "lara", "pw", display_name="Lara", is_active=True)

    def url(self, owner, endpoint, other=None):
        url = f"/api/authors/{owner.serial}/{endpoint}/"
        if other is not None:
            url += quote(other.id, safe="") + "/"
        return url

    def greg_follows_lara(self):
        self.client.force_login(self.greg)
        return self.client.put(self.url(self.greg, "following", self.lara))

    def test_follow(self):
        """following creates a pending request."""
        response = self.greg_follows_lara()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["type"], "follow")
        self.assertEqual(response.data["actor"]["id"], self.greg.id)
        self.assertEqual(response.data["object"]["id"], self.lara.id)
        self.assertFalse(Following.objects.get().accepted)

    def test_approve(self):
        """approving a request makes it a follow."""
        self.greg_follows_lara()
        self.client.force_login(self.lara)
        response = self.client.put(self.url(self.lara, "followers", self.greg))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(Following.objects.get().accepted)

    def test_deny(self):
        """denying a request deletes it."""
        self.greg_follows_lara()
        self.client.force_login(self.lara)
        response = self.client.delete(
            self.url(self.lara, "followers", self.greg))
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Following.objects.exists())

    def test_follow_requests(self):
        """pending requests are listed."""
        self.greg_follows_lara()
        self.client.force_login(self.lara)
        response = self.client.get(self.url(self.lara, "follow_requests"))
        self.assertEqual(response.status_code, 200)
        requests = response.data["follow_requests"]
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]["actor"]["id"], self.greg.id)

    def test_unfollow(self):
        """unfollowing deletes the follow."""
        self.greg_follows_lara()
        response = self.client.delete(
            self.url(self.greg, "following", self.lara))
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Following.objects.exists())