"""
Phase 2 tests for sending entries and images to remote authors, and for
cross-node visibility of entries other nodes push to us.

requests.post is mocked, so no real second node is needed.
"""
from unittest.mock import Mock, patch
from urllib.parse import quote

import base64
import requests
from cryptography.fernet import Fernet
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from social import comments, likes

from social.entry_federation import (
    RemoteEntryError, deliver_entry, 
    inbox_for, node_for, referenced_local_images,
    send_entry_to_inbox, store_remote_entry, sync_edited_entry,
)
from social.models import (
    Author, Comment, ContentType, Entry, EntryRecipient, Following,
    HOST_PREFIX, Like, RemoteNode, VisibilityType,
)
from social.templatetags.markdown_extras import render_markdown
from social.visibility import remote_audience

PUBLIC = VisibilityType.PUBLIC
UNLISTED = VisibilityType.UNLISTED
FRIENDS = VisibilityType.FRIENDS
DELETED = VisibilityType.DELETED

# key used to encrypt the outbound passwords saved on RemoteNode during tests
TEST_KEY = Fernet.generate_key().decode()

# two remote nodes (RemoteNode stores them with /api/ on the end)
NODE_B = "http://node-b.test/api/"
NODE_C = "http://node-c.test/api/"

# authors on node B
REMOTE_FRIEND = NODE_B + "authors/friend"          # follows us and we follow back
REMOTE_FOLLOWER = NODE_B + "authors/follower"      # follows us only
REMOTE_PENDING = NODE_B + "authors/pending"        # asked to follow us, not approved
REMOTE_FOLLOWED = NODE_B + "authors/followed"      # we follow them, they don't follow us
# author on node C
NODE_C_FOLLOWER = NODE_C + "authors/c-follower"

# any valid base64 works as image content here
PNG_B64 = "iVBORw0KGgo="


def add_node(url, username, password):
    """Save a remote node we share with, the way an admin would"""
    node = RemoteNode(api_base_url=url, outbound_username=username)
    node.set_outbound_password(password)
    node.save()
    return node


def ok(status_code=201):
    """A fake response from a remote inbox"""
    return Mock(status_code=status_code)


def posted(post):
    """(entry id, inbox url) for every call made to the mocked requests.post"""
    return [(call.kwargs["json"]["id"], call.args[0]) for call in post.call_args_list]


@override_settings(NODE_CREDENTIAL_KEY=TEST_KEY)
class FederationTestCase(TestCase):
    """Shared setup: one local author, two remote nodes, and every kind of relationship"""

    def setUp(self):
        self.author = Author.objects.create_user(username="author", password="pass123", is_active=True)
        self.node_b = add_node(NODE_B, "a-on-b", "secret-b")
        self.node_c = add_node(NODE_C, "a-on-c", "secret-c")
        local_follower = Author.objects.create_user(username="local", password="pass123", is_active=True)

        # remote friend: both directions accepted
        self.follow(REMOTE_FRIEND, self.author.id)
        self.follow(self.author.id, REMOTE_FRIEND)
        # remote followers on node B and node C
        self.follow(REMOTE_FOLLOWER, self.author.id)
        self.follow(NODE_C_FOLLOWER, self.author.id)
        # follow request that was never approved
        self.follow(REMOTE_PENDING, self.author.id, accepted=False)
        # one-sided: we follow them only
        self.follow(self.author.id, REMOTE_FOLLOWED)
        # local follower (reads entries from our own database)
        self.follow(local_follower.id, self.author.id)

    def follow(self, follower, following, accepted=True):
        Following.objects.create(follower=follower, following=following, accepted=accepted)

    def entry(self, visibility, content="hello", content_type=ContentType.PLAIN):
        return Entry.objects.create(author=self.author.id, title="t", content=content,
                                    contentType=content_type, visibility=visibility)


class RemoteAudienceTests(FederationTestCase):

    # each visibility goes to exactly the right remote authors; pending requests,
    # one-sided follows and local authors are never included
    def test_audience_for_each_visibility(self):
        followers = {REMOTE_FRIEND, REMOTE_FOLLOWER, NODE_C_FOLLOWER}
        expected = {PUBLIC: followers, UNLISTED: followers, FRIENDS: {REMOTE_FRIEND}, DELETED: set()}
        for visibility, audience in expected.items():
            with self.subTest(visibility=visibility):
                self.assertEqual(set(remote_audience(self.entry(visibility))), audience)


class NodeLookupTests(FederationTestCase):

    # an inbox URL matches its node; unknown and lookalike hosts match nothing
    def test_finds_node_by_url(self):
        self.assertEqual(node_for(inbox_for(REMOTE_FRIEND)), self.node_b)
        self.assertEqual(node_for(inbox_for(NODE_C_FOLLOWER)), self.node_c)
        self.assertIsNone(node_for("http://unknown.test/api/authors/x/inbox"))
        self.assertIsNone(node_for("http://node-b.test.evil/api/authors/x/inbox"))

    # disabling or removing a node stops sharing with it
    def test_disabled_or_removed_node_is_none(self):
        self.node_b.outbound_enabled = False
        self.node_b.save()
        self.assertIsNone(node_for(inbox_for(REMOTE_FRIEND)))
        self.node_c.delete()
        self.assertIsNone(node_for(inbox_for(NODE_C_FOLLOWER)))


class SendEntryTests(FederationTestCase):

    # posts the entry with HTTP Basic Auth and records the inbox for later edits/deletes
    @patch("social.entry_federation.requests.post", return_value=ok())
    def test_send_uses_basic_auth_and_records_recipient(self, post):
        entry = self.entry(PUBLIC)
        inbox = inbox_for(REMOTE_FRIEND)

        self.assertTrue(send_entry_to_inbox(entry, inbox))

        call = post.call_args
        self.assertEqual(call.args[0], inbox)
        self.assertEqual(call.kwargs["auth"], ("a-on-b", "secret-b"))
        self.assertEqual(call.kwargs["json"]["type"], "entry")
        self.assertEqual(call.kwargs["json"]["id"], entry.id)
        self.assertTrue(EntryRecipient.objects.filter(entry=entry, inbox_url=inbox).exists())

    # sending the same entry to the same inbox twice keeps one recipient row
    @patch("social.entry_federation.requests.post", return_value=ok())
    def test_sending_twice_keeps_one_recipient_row(self, post):
        entry = self.entry(PUBLIC)
        send_entry_to_inbox(entry, inbox_for(REMOTE_FRIEND))
        send_entry_to_inbox(entry, inbox_for(REMOTE_FRIEND))
        self.assertEqual(EntryRecipient.objects.filter(entry=entry).count(), 1)

    # an error response from the remote node isn't recorded as delivered
    @patch("social.entry_federation.requests.post", return_value=ok(500))
    def test_rejected_send_records_nothing(self, post):
        self.assertFalse(send_entry_to_inbox(self.entry(PUBLIC), inbox_for(REMOTE_FRIEND)))
        self.assertFalse(EntryRecipient.objects.exists())

    # a node that is down is only tried once, and other nodes still get their copy
    def test_dead_node_only_tried_once(self):
        def fake_post(url, **kwargs):
            if url.startswith(NODE_B):
                raise requests.ConnectTimeout()
            return ok()

        with patch("social.entry_federation.requests.post", side_effect=fake_post) as post:
            sent = deliver_entry(self.entry(PUBLIC))

        node_b_calls = [c for c in post.call_args_list if c.args[0].startswith(NODE_B)]
        self.assertEqual(len(node_b_calls), 1)
        self.assertEqual(sent, 1)


class CreateViewsSendTests(FederationTestCase):

    # creating a friends-only entry in the browser sends it only to the remote friend
    @patch("social.entry_federation.requests.post", return_value=ok())
    def test_browser_create_sends_entry(self, post):
        self.client.force_login(self.author)
        self.client.post(f"/authors/{self.author.serial}/entries/new/", {
            "title": "new", "content": "hello", "contentType": ContentType.PLAIN, "visibility": FRIENDS,
        })
        entry = Entry.objects.get(title="new")
        self.assertEqual(posted(post), [(entry.id, inbox_for(REMOTE_FRIEND))])

    # creating a public entry through the API sends it to all 3 remote followers
    @patch("social.entry_federation.requests.post", return_value=ok())
    def test_api_create_sends_entry(self, post):
        client = APIClient()
        client.force_authenticate(user=self.author)
        response = client.post(f"/api/authors/{self.author.serial}/entries/", {
            "title": "api", "content": "hello", "contentType": ContentType.PLAIN, "visibility": PUBLIC,
        }, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertCountEqual([inbox for _, inbox in posted(post)],
                              [inbox_for(REMOTE_FRIEND), inbox_for(REMOTE_FOLLOWER), inbox_for(NODE_C_FOLLOWER)])

    # regression: creating a markdown entry used to crash (missing image regex)
    @patch("social.entry_federation.requests.post", return_value=ok())
    def test_markdown_create_works(self, post):
        client = APIClient()
        client.force_authenticate(user=self.author)
        response = client.post(f"/api/authors/{self.author.serial}/entries/", {
            "title": "md", "content": "# hi", "contentType": ContentType.MARKDOWN, "visibility": PUBLIC,
        }, format="json")
        self.assertEqual(response.status_code, 201)


class PushImageTests(FederationTestCase):

    def image(self, visibility):
        return self.entry(visibility, PNG_B64, ContentType.PNG)

    def markdown(self, visibility, content):
        return self.entry(visibility, content, ContentType.MARKDOWN)

    # a friends-only image inside a public entry is only pushed to friends
    @patch("social.entry_federation.requests.post", return_value=ok())
    def test_friends_only_image_in_public_entry_only_reaches_friends(self, post):
        image = self.image(FRIENDS)
        entry = self.markdown(PUBLIC, f"![pic]({image.id}/image)")
        deliver_entry(entry)
        image_inboxes = [inbox for entry_id, inbox in posted(post) if entry_id == image.id]
        self.assertEqual(image_inboxes, [inbox_for(REMOTE_FRIEND)])

    # a public image inside a friends-only entry only goes to people who get the entry
    @patch("social.entry_federation.requests.post", return_value=ok())
    def test_public_image_in_friends_entry_only_goes_to_entry_receivers(self, post):
        image = self.image(PUBLIC)
        entry = self.markdown(FRIENDS, f"![pic]({image.id}/image)")
        deliver_entry(entry)
        self.assertCountEqual(posted(post), [(entry.id, inbox_for(REMOTE_FRIEND)),
                                             (image.id, inbox_for(REMOTE_FRIEND))])

    # only links to our own, non-deleted image entries are found (full or relative)
    def test_finds_full_and_relative_links_only(self):
        image = self.image(PUBLIC)
        deleted = self.image(DELETED)
        text = self.entry(PUBLIC)
        path = image.id[len(HOST_PREFIX):]
        content = "\n".join([
            f"![a](/{path}/image)",                         # relative link to our image
            f"![b]({image.id}/image)",                      # full link to our image
            f"![c]({deleted.id}/image)",                    # deleted image: ignored
            f"![d]({text.id}/image)",                       # not an image: ignored
            f"![e](http://elsewhere.test/{path}/image)",    # another node's URL: ignored
        ])
        self.assertEqual(referenced_local_images(self.markdown(PUBLIC, content)), [image])


class EditedEntryTests(FederationTestCase):

    # public -> friends-only: friend gets the new version, follower gets a DELETED notice with no content
    @patch("social.entry_federation.requests.post", return_value=ok())
    def test_narrowing_to_friends_only_hides_it_from_followers(self, post):
        entry = self.entry(PUBLIC, "old")
        deliver_entry(entry)
        post.reset_mock()

        entry.visibility = FRIENDS
        entry.content = "secret"
        entry.save()
        sync_edited_entry(entry)

        bodies = {call.args[0]: call.kwargs["json"] for call in post.call_args_list}
        self.assertEqual(bodies[inbox_for(REMOTE_FRIEND)]["content"], "secret")
        self.assertEqual(bodies[inbox_for(REMOTE_FOLLOWER)]["visibility"], DELETED)
        self.assertEqual(bodies[inbox_for(REMOTE_FOLLOWER)]["content"], "")
        self.assertEqual(list(EntryRecipient.objects.values_list("inbox_url", flat=True)),
                         [inbox_for(REMOTE_FRIEND)])

    # friends-only -> public: followers receive the entry for the first time
    @patch("social.entry_federation.requests.post", return_value=ok())
    def test_widening_to_public_reaches_new_followers(self, post):
        entry = self.entry(FRIENDS)
        deliver_entry(entry)
        post.reset_mock()

        entry.visibility = PUBLIC
        entry.save()
        sync_edited_entry(entry)

        self.assertCountEqual([call.args[0] for call in post.call_args_list],
                              [inbox_for(REMOTE_FRIEND), inbox_for(REMOTE_FOLLOWER), inbox_for(NODE_C_FOLLOWER)])

    # deleting an entry sends a DELETED notice to every inbox that had it
    @patch("social.entry_federation.requests.post", return_value=ok())
    def test_delete_notifies_everyone_who_had_it(self, post):
        entry = self.entry(PUBLIC)
        deliver_entry(entry)
        post.reset_mock()

        entry.visibility = DELETED
        entry.save()
        sync_edited_entry(entry)

        self.assertEqual(len(post.call_args_list), 3)
        for call in post.call_args_list:
            self.assertEqual(call.kwargs["json"]["visibility"], DELETED)

    # a notice that fails to send keeps the inbox so the next edit/delete retries it
    def test_failed_notice_is_kept_for_retry(self):
        entry = self.entry(FRIENDS)
        EntryRecipient.objects.create(entry=entry, inbox_url=inbox_for(REMOTE_FOLLOWER))
        with patch("social.entry_federation.requests.post", side_effect=requests.ConnectionError):
            sync_edited_entry(entry)
        self.assertTrue(EntryRecipient.objects.filter(inbox_url=inbox_for(REMOTE_FOLLOWER)).exists())


REMOTE_AUTHOR = NODE_B + "authors/remote"
REMOTE_COMMENTER = NODE_B + "authors/commenter"


def pushed(visibility, serial, content="hello", content_type=ContentType.PLAIN):
    """The entry JSON node B would POST to our inbox"""
    return {
        "type": "entry",
        "id": f"{REMOTE_AUTHOR}/entries/{serial}",
        "title": f"remote {visibility}",
        "contentType": content_type,
        "content": content,
        "visibility": visibility,
        "published": "2026-11-14T12:00:00Z",
        "author": {"type": "author", "id": REMOTE_AUTHOR, "displayName": "Remote", "host": NODE_B},
    }


def delete_notice(serial):
    """The delete notice node B would POST to our inbox"""
    return {"type": "entry", "id": f"{REMOTE_AUTHOR}/entries/{serial}",
            "author": {"id": REMOTE_AUTHOR}, "visibility": DELETED}


class ReceivedEntryVisibilityTests(TestCase):
    """Entries pushed to us by node B follow the same visibility rules as local ones"""

    def setUp(self):
        self.friend = Author.objects.create_user(username="friend", password="pass123", is_active=True)
        self.follower = Author.objects.create_user(username="follower", password="pass123", is_active=True)
        self.stranger = Author.objects.create_user(username="stranger", password="pass123", is_active=True)
        self.admin = Author.objects.create_user(username="admin", password="pass123", is_active=True, is_staff=True)

        # friend and the remote author follow each other; follower only follows them
        Following.objects.create(follower=self.friend.id, following=REMOTE_AUTHOR, accepted=True)
        Following.objects.create(follower=REMOTE_AUTHOR, following=self.friend.id, accepted=True)
        Following.objects.create(follower=self.follower.id, following=REMOTE_AUTHOR, accepted=True)

        # node B pushes one entry of each visibility, plus one that it later deletes
        self.entries = {}
        for visibility in (PUBLIC, UNLISTED, FRIENDS):
            self.entries[visibility] = store_remote_entry(pushed(visibility, visibility.lower()), NODE_B)
        store_remote_entry(pushed(FRIENDS, "gone"), NODE_B)
        self.entries[DELETED] = store_remote_entry(delete_notice("gone"), NODE_B)

    def login(self, viewer):
        self.client.logout()
        if viewer is not None:
            self.client.force_login(viewer)

    def stream_visibilities(self, viewer):
        self.login(viewer)
        entries = self.client.get("/api/stream/?size=100").json()["entries"]
        return {e["visibility"] for e in entries if e["id"].startswith(REMOTE_AUTHOR)}

    def link_works(self, viewer, entry):
        self.login(viewer)
        return self.client.get("/api/entries/" + quote(entry.id, safe="")).status_code == 200

    # stream: friend sees all 3, follower public + unlisted, everyone else public only
    def test_stream_matrix(self):
        cases = {
            "friend": (self.friend, {PUBLIC, UNLISTED, FRIENDS}),
            "follower": (self.follower, {PUBLIC, UNLISTED}),
            "stranger": (self.stranger, {PUBLIC}),
            "anonymous": (None, {PUBLIC}),
        }
        for name, (viewer, expected) in cases.items():
            with self.subTest(viewer=name):
                self.assertEqual(self.stream_visibilities(viewer), expected)

    # link: public/unlisted for anyone, friends-only for the friend, deleted for the admin only
    def test_link_matrix(self):
        cases = {
            "friend": (self.friend, {PUBLIC, UNLISTED, FRIENDS}),
            "follower": (self.follower, {PUBLIC, UNLISTED}),
            "stranger": (self.stranger, {PUBLIC, UNLISTED}),
            "anonymous": (None, {PUBLIC, UNLISTED}),
            "admin": (self.admin, {PUBLIC, UNLISTED, FRIENDS}),
        }
        for name, (viewer, allowed) in cases.items():
            for visibility, entry in self.entries.items():
                with self.subTest(viewer=name, visibility=visibility):
                    self.assertEqual(self.link_works(viewer, entry), visibility in allowed)

    # a delete keeps the row (soft delete), and a late edit can't bring it back
    def test_delete_keeps_row_and_cannot_be_undone(self):
        store_remote_entry(pushed(PUBLIC, "gone"), NODE_B)
        self.assertEqual(Entry.objects.get(id=f"{REMOTE_AUTHOR}/entries/gone").visibility, DELETED)

    # an edit from node B updates our copy
    def test_edit_replaces_content(self):
        store_remote_entry(pushed(PUBLIC, "public", content="edited"), NODE_B)
        self.assertEqual(Entry.objects.get(id=f"{REMOTE_AUTHOR}/entries/public").content, "edited")

    # a friends-only image from node B only loads for the friend
    def test_friends_only_image_only_loads_for_friend(self):
        image = store_remote_entry(pushed(FRIENDS, "img", PNG_B64, ContentType.PNG), NODE_B)
        url = "/api/entries/" + quote(image.id, safe="") + "/image"
        for viewer, expected in ((self.friend, 200), (self.follower, 404), (self.stranger, 404), (None, 404)):
            with self.subTest(viewer=viewer):
                self.login(viewer)
                self.assertEqual(self.client.get(url).status_code, expected)

    # markdown loads pushed images from our copy, and leaves images we don't have alone
    def test_markdown_image_links(self):
        image = store_remote_entry(pushed(FRIENDS, "img", PNG_B64, ContentType.PNG), NODE_B)
        html = render_markdown(f"![pic]({image.id}/image)")
        self.assertIn('src="/api/entries/' + quote(image.id, safe="") + '/image"', html)

        unknown = REMOTE_AUTHOR + "/entries/never-pushed/image"
        self.assertIn(f'src="{unknown}"', render_markdown(f"![pic]({unknown})"))

    # bad or spoofed entries are rejected instead of saved
    def test_rejects_bad_or_spoofed_entries(self):
        cases = {
            "sent by the wrong node": (pushed(PUBLIC, "x"), NODE_C),
            "id not under its author": (dict(pushed(PUBLIC, "x"), id=NODE_B + "authors/other/entries/x"), NODE_B),
            "unknown visibility": (dict(pushed(PUBLIC, "x"), visibility="SECRET"), NODE_B),
            "image not base64": (pushed(PUBLIC, "x", "not base64!", ContentType.PNG), NODE_B),
            "not an entry": (dict(pushed(PUBLIC, "x"), type="like"), NODE_B),
            "claims a local author": (dict(pushed(PUBLIC, "x"), author={"id": self.friend.id}), NODE_B),
        }
        for name, (data, node_host) in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(RemoteEntryError):
                    store_remote_entry(data, node_host)


class OutgoingCommentLikeTests(FederationTestCase):
    """Comments and likes on a remote entry are sent to that entry's author's inbox."""

    def remote_entry(self):
        return Entry.objects.create(author=REMOTE_FRIEND, title="Remote entry", content="hi",
                                    contentType=ContentType.PLAIN, visibility=PUBLIC)

    @patch("social.entry_federation.requests.post", return_value=ok())
    def test_comment_on_remote_entry_is_sent(self, post):
        entry = self.remote_entry()
        comments.create_comment(self.author.id, entry.id, "Nice post!")
        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], inbox_for(REMOTE_FRIEND))
        self.assertEqual(post.call_args.kwargs["json"]["type"], "comment")

    @patch("social.entry_federation.requests.post", return_value=ok())
    def test_like_on_remote_entry_is_sent(self, post):
        entry = self.remote_entry()
        likes.like_entry(self.author.id, entry.id)
        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], inbox_for(REMOTE_FRIEND))
        self.assertEqual(post.call_args.kwargs["json"]["type"], "like")

    @patch("social.entry_federation.requests.post", return_value=ok())
    def test_like_on_remote_comment_is_sent_to_entry_owner(self, post):
        entry = self.remote_entry()
        comment = Comment.objects.create(
            author=REMOTE_FRIEND, entry=entry.id, comment="Remote comment",
            contentType=ContentType.PLAIN,
        )

        comments.like_comment(self.author.id, comment.id)

        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], inbox_for(REMOTE_FRIEND))
        self.assertEqual(post.call_args.kwargs["json"]["type"], "like")
        self.assertEqual(post.call_args.kwargs["json"]["object"], comment.id)

    @patch("social.entry_federation.requests.post", return_value=ok())
    def test_local_friends_entry_comment_is_in_remote_friend_preview(self, post):
        entry = self.entry(FRIENDS)

        comment = comments.create_comment(self.author.id, entry.id, "Hello, friend!")

        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], inbox_for(REMOTE_FRIEND))
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["type"], "entry")
        self.assertEqual(payload["comments"]["src"][0]["id"], comment.id)

    @patch("social.entry_federation.requests.post", return_value=ok())
    def test_local_friends_entry_like_is_in_remote_friend_preview(self, post):
        entry = self.entry(FRIENDS)

        likes.like_entry(self.author.id, entry.id)

        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], inbox_for(REMOTE_FRIEND))
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["type"], "entry")
        self.assertEqual(payload["likes"]["count"], 1)
        self.assertEqual(payload["likes"]["src"][0]["object"], entry.id)

    @patch("social.entry_federation.requests.post", return_value=ok())
    def test_local_friends_entry_comment_like_is_in_remote_friend_preview(self, post):
        entry = self.entry(FRIENDS)
        comment = comments.create_comment(self.author.id, entry.id, "Hello, friend!")
        post.reset_mock()

        comments.like_comment(self.author.id, comment.id)

        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], inbox_for(REMOTE_FRIEND))
        payload = post.call_args.kwargs["json"]
        preview_comment = payload["comments"]["src"][0]
        self.assertEqual(preview_comment["id"], comment.id)
        self.assertEqual(preview_comment["likes"]["count"], 1)
        self.assertEqual(preview_comment["likes"]["src"][0]["object"], comment.id)
        

def basic(username, password):
    """Authorization header value for HTTP Basic Auth"""
    return "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode()


@override_settings(NODE_CREDENTIAL_KEY=TEST_KEY)
class InboxTests(TestCase):
    """Node B POSTs entries to our author's inbox over HTTP, the way it would across two nodes"""

    def setUp(self):
        self.author = Author.objects.create_user(username="author", password="pass123", is_active=True)
        self.url = f"/api/authors/{self.author.serial}/inbox"
        # our author and the remote author are friends
        Following.objects.create(follower=self.author.id, following=REMOTE_AUTHOR, accepted=True)
        Following.objects.create(follower=REMOTE_AUTHOR, following=self.author.id, accepted=True)

        # node B may send to us
        node = RemoteNode(api_base_url=NODE_B, outbound_username="a-on-b", outbound_enabled=False,
                          inbound_username="b-on-us", inbound_enabled=True)
        node.set_inbound_password("secret")
        node.save()

        self.node_client = APIClient()
        self.node_client.credentials(HTTP_AUTHORIZATION=basic("b-on-us", "secret"))

    def send(self, data):
        return self.node_client.post(self.url, data, format="json")

    def local_entry(self, visibility=PUBLIC):
        return Entry.objects.create(
            author=self.author.id,
            title="Local entry",
            content="Hello from our node",
            contentType=ContentType.PLAIN,
            visibility=visibility,
        )

    def remote_activity_author(self):
        return {
            "type": "author",
            "id": REMOTE_AUTHOR,
            "displayName": "Remote Friend",
            "host": NODE_B,
        }

    def remote_activity_author_for(self, author_id):
        return {
            "type": "author",
            "id": author_id,
            "displayName": "Remote Friend",
            "host": NODE_B,
        }

    def remote_comment(self, entry_id, author_id=REMOTE_AUTHOR, serial="comment-1"):
        return {
            "type": "comment",
            "id": author_id + "/commented/" + serial,
            "author": self.remote_activity_author_for(author_id),
            "entry": entry_id,
            "contentType": ContentType.PLAIN,
            "comment": "Hello from another node!",
            "published": "2026-11-14T12:00:00Z",
        }

    def remote_like(self, object_id, author_id=REMOTE_AUTHOR, serial="like-1"):
        return {
            "type": "like",
            "id": author_id + "/liked/" + serial,
            "author": self.remote_activity_author_for(author_id),
            "object": object_id,
            "published": "2026-11-14T12:00:00Z",
        }

    def friends_only_remote_copy(self, serial="friends"):
        for follower, following in ((REMOTE_COMMENTER, REMOTE_AUTHOR),
                                   (REMOTE_AUTHOR, REMOTE_COMMENTER)):
            Following.objects.create(follower=follower, following=following, accepted=True)
        return store_remote_entry(pushed(FRIENDS, serial), NODE_B, self.author.id)

    def enable_outbound_to_node_b(self):
        node = RemoteNode.objects.get(api_base_url=NODE_B)
        node.outbound_enabled = True
        node.set_outbound_password("outbound-secret")
        node.save()

    def stream_titles(self):
        self.client.force_login(self.author)
        return {e["title"] for e in self.client.get("/api/stream/").json()["entries"]}

    
    # a pushed friends-only entry is saved and shows in our author's stream
    def test_pushed_entry_reaches_stream(self):
        self.assertEqual(self.send(pushed(FRIENDS, "one")).status_code, 200)
        self.assertIn(f"remote {FRIENDS}", self.stream_titles())

    # an edit replaces our copy instead of adding a second one
    def test_edit_through_inbox_updates_copy(self):
        self.send(pushed(PUBLIC, "one"))
        self.assertEqual(self.send(pushed(PUBLIC, "one", content="edited")).status_code, 200)
        entries = Entry.objects.filter(author=REMOTE_AUTHOR)
        self.assertEqual(entries.count(), 1)
        self.assertEqual(entries.get().content, "edited")

    # a delete notice (the shape our node sends) hides it from the stream but keeps the row
    def test_delete_through_inbox_hides_entry(self):
        self.send(pushed(PUBLIC, "one"))
        notice = dict(pushed(PUBLIC, "one"), title="", content="", visibility=DELETED)
        self.assertEqual(self.send(notice).status_code, 200)
        self.assertEqual(Entry.objects.get(id=f"{REMOTE_AUTHOR}/entries/one").visibility, DELETED)
        self.assertEqual(self.stream_titles(), set())

    # missing or wrong credentials, or a local user's session, can't post to the inbox
    def test_inbox_rejects_non_nodes(self):
        self.assertEqual(APIClient().post(self.url, pushed(PUBLIC, "one"), format="json").status_code, 401)
        wrong = APIClient()
        wrong.credentials(HTTP_AUTHORIZATION=basic("b-on-us", "wrong"))
        self.assertEqual(wrong.post(self.url, pushed(PUBLIC, "one"), format="json").status_code, 401)
        self.client.force_login(self.author)
        self.assertEqual(self.client.post(self.url, pushed(PUBLIC, "one"), content_type="application/json").status_code, 403)
        self.assertFalse(Entry.objects.exists())

    # node B can't push an entry written by an author on node C
    def test_inbox_rejects_spoofed_entry(self):
        data = dict(pushed(PUBLIC, "x"), id=NODE_C + "authors/c/entries/x", author={"id": NODE_C + "authors/c"})
        self.assertEqual(self.send(data).status_code, 400)
        self.assertFalse(Entry.objects.exists())

    # a pushed entry in the stream links to a page that opens, and its author isn't a broken profile link
    def test_stream_page_links_open_pushed_entry(self):
        self.send(pushed(PUBLIC, "one"))
        self.client.force_login(self.author)
        html = self.client.get("/stream/").content.decode()
        link = "/entries/" + quote(f"{REMOTE_AUTHOR}/entries/one", safe="") + "/"
        self.assertIn(f'href="{link}"', html)
        self.assertNotIn('href="/authors/remote/"', html)
        self.assertContains(self.client.get(link), "remote PUBLIC")

    # local node can receive a comment from a remote node
    def test_inbox_receives_remote_comment(self):
        entry = self.local_entry()
        data = self.remote_comment(entry.id)

        response = self.send(data)

        self.assertEqual(response.status_code, 200)

        comment = Comment.objects.get(id=data["id"])
        self.assertEqual(comment.author, REMOTE_AUTHOR)
        self.assertEqual(comment.entry, entry.id)
        self.assertEqual(comment.comment, "Hello from another node!")

        # Receiving the same activity again must not create a duplicate
        self.assertEqual(self.send(data).status_code, 200)
        self.assertEqual(Comment.objects.filter(entry=entry.id).count(), 1)

    # local node can receive a like from a remote node on an entry
    def test_inbox_receives_remote_like_on_entry(self):
        entry = self.local_entry()
        data = self.remote_like(entry.id)

        response = self.send(data)

        self.assertEqual(response.status_code, 200)

        like = Like.objects.get(id=data["id"])
        self.assertEqual(like.author, REMOTE_AUTHOR)
        self.assertEqual(like.object, entry.id)

        # Duplicate delivery should not create another like
        self.assertEqual(self.send(data).status_code, 200)
        self.assertEqual(Like.objects.filter(object=entry.id).count(), 1)

    # local node can receive a like from a remote node on a comment
    def test_inbox_receives_remote_like_on_comment(self):
        entry = self.local_entry()
        comment_data = self.remote_comment(entry.id)

        self.assertEqual(self.send(comment_data).status_code, 200)

        data = self.remote_like(comment_data["id"])
        data["id"] = REMOTE_AUTHOR + "/liked/like-on-comment"

        response = self.send(data)

        self.assertEqual(response.status_code, 200)

        like = Like.objects.get(id=data["id"])
        self.assertEqual(like.object, comment_data["id"])
        self.assertEqual(like.author, REMOTE_AUTHOR)

    @patch("social.entry_federation.requests.post", return_value=ok())
    def test_inbox_accepts_and_forwards_comment_for_active_friends_copy(self, post):
        entry = self.friends_only_remote_copy("comment-copy")
        self.enable_outbound_to_node_b()
        data = self.remote_comment(entry.id, author_id=REMOTE_COMMENTER, serial="on-copy")

        response = self.send(data)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Comment.objects.get(id=data["id"]).entry, entry.id)
        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], inbox_for(REMOTE_AUTHOR))
        self.assertEqual(post.call_args.kwargs["json"]["id"], data["id"])

        # retries stay idempotent and don't forward the same activity again
        self.assertEqual(self.send(data).status_code, 200)
        self.assertEqual(Comment.objects.filter(entry=entry.id).count(), 1)
        post.assert_called_once()

    @patch("social.entry_federation.requests.post", return_value=ok())
    def test_inbox_accepts_and_forwards_like_for_active_friends_copy(self, post):
        entry = self.friends_only_remote_copy("like-copy")
        comment_data = self.remote_comment(entry.id, serial="existing")
        Comment.objects.create(
            id=comment_data["id"], author=REMOTE_AUTHOR, entry=entry.id,
            comment=comment_data["comment"], contentType=ContentType.PLAIN,
        )
        self.enable_outbound_to_node_b()
        data = self.remote_like(entry.id, author_id=REMOTE_COMMENTER, serial="entry-like")

        response = self.send(data)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Like.objects.get(id=data["id"]).object, entry.id)
        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], inbox_for(REMOTE_AUTHOR))
        self.assertEqual(post.call_args.kwargs["json"]["id"], data["id"])

    @patch("social.entry_federation.requests.post", return_value=ok())
    def test_inbox_accepts_and_forwards_like_on_comment_for_active_copy(self, post):
        entry = self.friends_only_remote_copy("comment-like-copy")
        comment_id = REMOTE_AUTHOR + "/commented/existing"
        Comment.objects.create(
            id=comment_id, author=REMOTE_AUTHOR, entry=entry.id,
            comment="Remote comment", contentType=ContentType.PLAIN,
        )
        self.enable_outbound_to_node_b()
        data = self.remote_like(comment_id, author_id=REMOTE_COMMENTER, serial="comment-like")

        response = self.send(data)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Like.objects.get(id=data["id"]).object, comment_id)
        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], inbox_for(REMOTE_AUTHOR))
        self.assertEqual(post.call_args.kwargs["json"]["object"], comment_id)

    def test_friends_entry_update_imports_and_displays_new_comments_and_likes(self):
        initial = pushed(FRIENDS, "updated-with-interactions")
        self.assertEqual(self.send(initial).status_code, 200)
        entry_id = initial["id"]

        comment_data = self.remote_comment(entry_id, author_id=REMOTE_COMMENTER, serial="new")
        comment_like = self.remote_like(
            comment_data["id"], author_id=REMOTE_AUTHOR, serial="on-new-comment",
        )
        comment_data["likes"] = {
            "type": "likes", "id": comment_data["id"] + "/likes", "count": 1,
            "src": [comment_like],
        }
        entry_like = self.remote_like(entry_id, author_id=REMOTE_AUTHOR, serial="on-entry")
        update = pushed(FRIENDS, "updated-with-interactions")
        update["comments"] = {
            "type": "comments", "id": entry_id + "/comments", "count": 1,
            "src": [comment_data],
        }
        update["likes"] = {
            "type": "likes", "id": entry_id + "/likes", "count": 1,
            "src": [entry_like],
        }

        self.assertEqual(self.send(update).status_code, 200)
        self.assertEqual(Comment.objects.get(id=comment_data["id"]).entry, entry_id)
        self.assertTrue(Like.objects.filter(id=comment_like["id"], object=comment_data["id"]).exists())
        self.assertTrue(Like.objects.filter(id=entry_like["id"], object=entry_id).exists())

        self.client.force_login(self.author)
        entry_url = "/entries/" + quote(entry_id, safe="") + "/"
        self.assertContains(self.client.get(entry_url), "Likes: 1")
        comments_url = reverse("comment_section_fqid", kwargs={"entry_fqid": entry_id})
        comments_page = self.client.get(comments_url)
        self.assertContains(comments_page, "Hello from another node!")
        self.assertContains(comments_page, "Likes: 1")

    def test_inbox_rejects_friends_only_copy_activity_from_nonfriend(self):
        entry = self.friends_only_remote_copy("nonfriend-copy")
        stranger = NODE_B + "authors/stranger"
        data = self.remote_comment(entry.id, author_id=stranger, serial="not-a-friend")

        response = self.send(data)

        self.assertEqual(response.status_code, 400)
        self.assertFalse(Comment.objects.filter(entry=entry.id).exists())

    # node B can't push a comment that is from node C
    def test_inbox_rejects_comment_from_wrong_node(self):
        entry = self.local_entry()
        data = self.remote_comment(entry.id)

        # Node B attempts to send an activity belonging to node C.
        spoofed_author = NODE_C + "authors/spoofed"
        data["author"] = {
            "type": "author",
            "id": spoofed_author,
            "displayName": "Spoofed Author",
        }
        data["id"] = spoofed_author + "/commented/fake"

        response = self.send(data)

        self.assertEqual(response.status_code, 400)
        self.assertFalse(Comment.objects.exists())

    # can't recieve comment on an entry that doesn't exist
    def test_inbox_rejects_comment_on_missing_entry(self):
        data = self.remote_comment(HOST_PREFIX + "api/entries/nonexistent")

        response = self.send(data)

        self.assertEqual(response.status_code, 400)
        self.assertFalse(Comment.objects.exists())

    # can't recieve like on an entry or comment that doesn't exist
    def test_inbox_rejects_like_on_missing_object(self):
        data = self.remote_like(HOST_PREFIX + "api/entries/nonexistent")

        response = self.send(data)

        self.assertEqual(response.status_code, 400)
        self.assertFalse(Like.objects.exists())
        
class BackfillTests(FederationTestCase):
    """Entries posted before a relationship existed are sent once it starts."""

    @patch("social.entry_federation.requests.post", return_value=ok())
    def test_approving_remote_follower_sends_older_entries(self, post):
        new_follower = NODE_B + "authors/newcomer"
        public = self.entry(PUBLIC)
        self.entry(FRIENDS)  # not a friend, so this one isn't sent to them
        self.follow(new_follower, self.author.id, accepted=False)
        post.reset_mock()

        self.client.force_login(self.author)
        self.client.post("/follow-requests/approve/", {"follower_id": new_follower})

        to_newcomer = [entry_id for entry_id, inbox in posted(post) if inbox == inbox_for(new_follower)]
        self.assertEqual(to_newcomer, [public.id])

    @patch("social.entry_federation.fetch_remote_author")
    @patch("social.entry_federation.requests.post", return_value=ok())
    def test_following_back_sends_older_friends_only_entries(self, post, fetch):
        fan = NODE_B + "authors/fan"
        fetch.return_value = {"type": "author", "id": fan, "displayName": "Fan", "host": NODE_B}
        friends_only = self.entry(FRIENDS)
        self.follow(fan, self.author.id)  # they already follow us
        post.reset_mock()

        self.client.force_login(self.author)
        self.client.post("/follow/", {"author_id": fan})  # Follow back

        sent = [(c.kwargs["json"]["id"], c.args[0]) for c in post.call_args_list
                if c.kwargs["json"].get("type") == "entry"]
        self.assertIn((friends_only.id, inbox_for(fan)), sent)
