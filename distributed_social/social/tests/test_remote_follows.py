"""
Tests for following authors on other nodes.
"""

from unittest.mock import MagicMock, patch
from urllib.parse import quote

from cryptography.fernet import Fernet
from django.test import TestCase, override_settings

from social import entry_federation
from social.models import Author, Following, RemoteNode

REMOTE_ID = "https://node-b.example.com/api/authors/222"
REMOTE_AUTHOR = {"type": "author", "id": REMOTE_ID, "displayName": "Steph Remote",
                 "host": "https://node-b.example.com/api/"}


class FollowRemoteAuthorTests(TestCase):
    """As an author, I want to follow remote authors, so that I can see their entries."""

    def setUp(self):
        self.greg = Author.objects.create_user(
            "greg", "pw", display_name="Greg", is_active=True)
        self.client.force_login(self.greg)
        self.url = f"/api/authors/{self.greg.serial}/following/{quote(REMOTE_ID, safe='')}/"

    @patch("social.entry_federation.post_to_inbox", return_value=True)
    @patch("social.entry_federation.fetch_remote_author", return_value=REMOTE_AUTHOR)
    def test_follow_remote_author(self, fetch, post):
        self.assertEqual(self.client.put(self.url).status_code, 201)

        # the follow request was sent to their inbox
        inbox_url, payload = post.call_args.args
        self.assertEqual(inbox_url, REMOTE_ID + "/inbox")
        self.assertEqual(payload["type"], "follow")
        self.assertEqual(payload["actor"]["id"], self.greg.id)
        self.assertEqual(payload["object"]["id"], REMOTE_ID)

        # followed right away, and their profile saved locally
        self.assertTrue(Following.objects.get().accepted)
        self.assertEqual(Author.objects.get(id=REMOTE_ID).display_name, "Steph Remote")

    @patch("social.entry_federation.fetch_remote_author", return_value=None)
    def test_unknown_remote_author(self, fetch):
        self.assertEqual(self.client.put(self.url).status_code, 404)
        self.assertFalse(Following.objects.exists())

    @patch("social.entry_federation.post_to_inbox", return_value=False)
    @patch("social.entry_federation.fetch_remote_author", return_value=REMOTE_AUTHOR)
    def test_unreachable_node(self, fetch, post):
        self.assertEqual(self.client.put(self.url).status_code, 502)
        self.assertFalse(Following.objects.exists())
    
    @patch("social.entry_federation.post_to_inbox", return_value=True)
    @patch("social.entry_federation.fetch_remote_author", return_value=REMOTE_AUTHOR)
    def test_follow_form(self, fetch, post):
        response = self.client.post("/follow/", {"author_id": REMOTE_ID})
        self.assertRedirects(response, f"/authors/{self.greg.serial}/")
        self.assertTrue(Following.objects.filter(follower=self.greg.id, following=REMOTE_ID).exists())

    def test_follow_back_button(self):
        Following.objects.create(follower=REMOTE_ID, following=self.greg.id, accepted=True)
        profile = f"/authors/{self.greg.serial}/"
        self.assertContains(self.client.get(profile), "Follow back")

        # once Greg follows them back, the button is gone
        Following.objects.create(follower=self.greg.id, following=REMOTE_ID, accepted=True)
        self.assertNotContains(self.client.get(profile), "Follow back")

@override_settings(NODE_CREDENTIAL_KEY=Fernet.generate_key().decode())
class PostToInboxTests(TestCase):
    """post_to_inbox only contacts connected nodes, using their Basic Auth credentials."""

    def setUp(self):
        node = RemoteNode(api_base_url="https://node-b.example.com/",
                          outbound_username="node", outbound_enabled=True)
        node.set_outbound_password("secret")
        node.save()

    @patch("social.entry_federation.requests.post", return_value=MagicMock(status_code=201))
    def test_sends_with_basic_auth(self, post):
        self.assertTrue(entry_federation.post_to_inbox(REMOTE_ID + "/inbox", {"type": "follow"}))
        self.assertEqual(post.call_args.kwargs["auth"], ("node", "secret"))

    @patch("social.entry_federation.requests.post")
    def test_unconnected_node_not_contacted(self, post):
        self.assertFalse(entry_federation.post_to_inbox(
            "https://node-x.example.com/api/authors/9/inbox", {}))
        post.assert_not_called()

class StoreFollowRequestTests(TestCase):
    """A follow request from another node becomes a pending request."""
    def test_incoming_follow_is_pending(self):
        lara = Author.objects.create_user("lara", "pw", display_name="Lara", is_active=True)
        data = {"type": "follow", "actor": REMOTE_AUTHOR, "object": {"type": "author", "id": lara.id}}

        entry_federation.store_follow_request(data, "https://node-b.example.com/api/", lara.id)

        self.assertFalse(Following.objects.get(follower=REMOTE_ID, following=lara.id).accepted)
        self.assertEqual(Author.objects.get(id=REMOTE_ID).display_name, "Steph Remote")
        
@override_settings(NODE_CREDENTIAL_KEY=Fernet.generate_key().decode())
class FetchRemoteAuthorsTests(TestCase):
    """The follow dropdown lists the authors on connected nodes."""

    def setUp(self):
        node = RemoteNode(api_base_url="https://node-b.example.com/api/",
                          outbound_username="node", outbound_enabled=True)
        node.set_outbound_password("secret")
        node.save()

    @patch("social.entry_federation.requests.get")
    def test_lists_authors_from_connected_nodes(self, get):
        get.return_value = MagicMock(status_code=200,
                                     json=lambda: {"type": "authors", "authors": [REMOTE_AUTHOR]})
        self.assertEqual(entry_federation.fetch_remote_authors(), [REMOTE_AUTHOR])
        self.assertEqual(get.call_args.args[0], "https://node-b.example.com/api/authors/")