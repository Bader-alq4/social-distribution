from social import follows
from social import follows
from social import follows
from django.core import serializers
from django.core import serializers
from django.core import serializers
import _frozen_importlib_external
import json

from django.test import TestCase
from rest_framework.renderers import JSONRenderer

from social.models import Author, Comment, Entry, Like
from social.serializers import (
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
        # FIXED: AuthorSerializer's field is "displayName", not "display_name"
        self.assertEqual(data["author"]["displayName"], "Alice")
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
        # FIXED: FollowingSerializer's declared fields are "actor"/"object"
        # (sourced from follower/following internally), not "follower"/"following"
        serializer = FollowingSerializer(data={
        "actor": {"id": remote, "display_name": "Bob"},
        "object": {"id": self.author.pk},
    })
        serializer.is_valid(raise_exception=True)
        follow = serializer.save()
        data = FollowingSerializer(follow, context={"authors": {
        remote: {"display_name": "Bob", "password": "never expose this"},
    }}).data
        self.assertEqual(data["actor"], {
        "id": remote,
        "type": "author",
        "host": "https://remote.example/api/",
        "web": "https://remote.example/authors/bob",
        "displayName": "Bob",
        "profileImage": None,
        "github": None,
    })
        self.assertEqual(Author.objects.count(), 1)
        # No context -> unknown profile falls back to a bare {"id": ...} shape
        self.assertEqual(FollowingSerializer(follow).data["actor"], {"id": remote})

    def test_invalid_nested_author_is_rejected(self):
        for author in ("https://remote.example/authors/bob", {}, {"id": "invalid"}):
            serializer = LikeSerializer(data={
                "author": author, "object": "https://remote.example/entries/1",
            })
            self.assertFalse(serializer.is_valid())
            self.assertIn("author", serializer.errors)

    def test_author_import_has_unusable_password_and_remains_inactive(self):
        serializer = AuthorSerializer(data={
            "username": "bob",
            "displayName": "Bob",
            "profileImage": "https://example.com/avatar.png",
        })
        serializer.is_valid(raise_exception=True)
        author = serializer.save()
        self.assertFalse(author.has_usable_password())
        self.assertFalse(author.is_active)

    def test_public_profile_import_without_username_gets_unique_inactive_account(self):
        payload = {'displayName': 'Remote Author', 'profileImage': 'https://example.com/a.png'}
        imported = []
        for _ in range(2):
            serializer = AuthorSerializer(data=payload)
            serializer.is_valid(raise_exception=True)
            author = serializer.save()
            imported.append(author)
            self.assertFalse(author.has_usable_password())
            self.assertFalse(author.is_active)
            self.assertNotIn('username', AuthorSerializer(author).data)
        self.assertNotEqual(imported[0].username, imported[1].username)

    def test_profile_update_cannot_change_login_username(self):
        serializer = AuthorSerializer(self.author, data={'username': 'renamed'}, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        self.author.refresh_from_db()
        self.assertEqual(self.author.username, 'alice')

    def test_author_serializer_only_accepts_public_profile_fields(self):
        serializer = AuthorSerializer(data={
            'displayName': 'Imported', 'profileImage': 'https://example.com/a.png',
            'username': 'alice', 'password': 'secret', 'is_active': True,
            'is_staff': True, 'is_superuser': True,
        })
        self.assertEqual(set(serializer.fields), {'id', 'displayName', 'profileImage', 'github'})
        serializer.is_valid(raise_exception=True)
        self.assertEqual(set(serializer.validated_data), {'display_name', 'profile_image'})
        author = serializer.save()
        self.assertNotEqual(author.username, 'alice')
        self.assertFalse(author.has_usable_password())
        self.assertFalse(author.is_active)
        self.assertFalse(author.is_staff)
        self.assertFalse(author.is_superuser)
