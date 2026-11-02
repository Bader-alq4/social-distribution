from unittest.mock import patch

from django.test import SimpleTestCase

from social.models import Author
from social.serializers import AuthorSerializer, LikeSerializer


class NestedAuthorTests(SimpleTestCase):
    fqid = "https://remote.example/api/authors/bob"

    def serialize_profile(self, profile):
        return LikeSerializer(
            {"author": self.fqid, "object": "https://remote.example/entries/1"},
            context={"authors": {self.fqid: profile}},
        ).data["author"]

    def test_api_dictionary_preserves_remote_metadata_and_excludes_private_fields(self):
        profile = {
            "id": "https://wrong.example/authors/1",
            "displayName": "Bob",
            "profileImage": "https://remote.example/avatar.png",
            "github": "https://github.com/bob",
            "host": "https://remote.example/api/",
            "web": "https://remote.example/people/bob",
            "password": "private",
            "is_superuser": True,
        }
        data = self.serialize_profile(profile)
        self.assertEqual(data, {
            "id": self.fqid, "displayName": "Bob",
            "profileImage": profile["profileImage"], "github": profile["github"],
            "type": "author", "host": profile["host"], "web": profile["web"],
        })

    def test_model_style_dictionary_uses_author_aliases_and_remote_defaults(self):
        data = self.serialize_profile({"display_name": "Bob", "profile_image": None})
        self.assertEqual(data["displayName"], "Bob")
        self.assertIsNone(data["profileImage"])
        self.assertEqual(data["type"], "author")
        self.assertEqual(data["host"], "https://remote.example/api/")
        self.assertEqual(data["web"], "https://remote.example/authors/bob")

    def test_author_instance_matches_author_serializer(self):
        author = Author(id=self.fqid, display_name="Bob", profile_image=None)
        self.assertEqual(self.serialize_profile(author), AuthorSerializer(author).data)

    def test_local_lookup_matches_author_serializer(self):
        author = Author(id=self.fqid, display_name="Bob", profile_image=None)
        with patch("social.serializers.Author.objects.filter") as lookup:
            lookup.return_value.first.return_value = author
            data = LikeSerializer({
                "author": self.fqid, "object": "https://remote.example/entries/1",
            }).data["author"]
        self.assertEqual(data, AuthorSerializer(author).data)

    def test_nested_input_still_extracts_only_the_fqid(self):
        serializer = LikeSerializer(data={
            "author": {"id": self.fqid, "displayName": "Bob", "type": "author"},
            "object": "https://remote.example/entries/1",
        })
        serializer.is_valid(raise_exception=True)
        self.assertEqual(serializer.validated_data["author"], self.fqid)
