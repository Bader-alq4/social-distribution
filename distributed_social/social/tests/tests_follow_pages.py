from django.test import TestCase, SimpleTestCase

from social.models import Author, Following
from social.views import node_label

class FollowPagesTest(TestCase):
    """The follow buttons and pages"""
    def setUp(self):
        self.greg = Author.objects.create_user(
            "greg", "pw", display_name="Greg", is_active=True)
        self.lara = Author.objects.create_user(
            "lara", "pw", display_name="Lara", is_active=True)

    def page(self, url):
        return self.client.get(url).content.decode()

    def profile(self, author):
        return f"/authors/{author.serial}/"

    def test_follow_button_sends_request(self):
        """the Follow button sends a follow request."""
        self.client.force_login(self.greg)
        self.assertIn(">Follow</button>", self.page(self.profile(self.lara)))
        self.client.post(f"/authors/{self.lara.serial}/follow/")
        self.assertFalse(Following.objects.get().accepted)
        self.assertIn("Cancel follow request",
                      self.page(self.profile(self.lara)))

    def test_requests_page_approve(self):
        """requests are listed and can be approved."""
        Following.objects.create(follower=self.greg.id, following=self.lara.id)
        self.client.force_login(self.lara)
        html = self.page("/follow-requests/")
        self.assertIn("Greg", html)
        self.assertIn("Approve", html)
        self.client.post("/follow-requests/approve/", {"follower_id": self.greg.id})
        self.assertTrue(Following.objects.get().accepted)
        self.assertIn("No follow requests.", self.page("/follow-requests/"))

    def test_requests_page_deny(self):
        """requests can be denied."""
        Following.objects.create(follower=self.greg.id, following=self.lara.id)
        self.client.force_login(self.lara)
        self.client.post("/follow-requests/deny/", {"follower_id": self.greg.id})
        self.assertFalse(Following.objects.exists())

    def test_unfollow_button(self):
        """the Unfollow button removes the follow."""
        Following.objects.create(
            follower=self.greg.id, following=self.lara.id, accepted=True)
        self.client.force_login(self.greg)
        self.assertIn(">Unfollow</button>", self.page(self.profile(self.lara)))
        self.client.post(f"/authors/{self.lara.serial}/unfollow/")
        self.assertFalse(Following.objects.exists())

    def test_own_profile_lists_followers_and_friends(self):
        """my profile shows followers, following and friends."""
        Following.objects.create(
            follower=self.greg.id, following=self.lara.id, accepted=True)
        Following.objects.create(
            follower=self.lara.id, following=self.greg.id, accepted=True)
        self.client.force_login(self.lara)
        html = self.page(self.profile(self.lara))
        friends = html.split("<h2>Friends</h2>")[1].split("<h2>Followers</h2>")[0]
        self.assertIn(">Greg</a>", friends)
        self.assertNotIn(">Follow</button>", html)

    def test_buttons_need_login(self):
        response = self.client.post(f"/authors/{self.lara.serial}/follow/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("login", response["Location"])
        
REMOTE_ID = "https://node-b.example.com/api/authors/222"

class RemoteFollowRequestPageTests(TestCase):
    """Follow requests from authors on other nodes appear and can be answered"""
    
    def setUp(self):
        self.lara = Author.objects.create_user(
            "lara", "pw", display_name="Lara", is_active=True)
        Following.objects.create(follower=REMOTE_ID, following=self.lara.id)
        self.client.force_login(self.lara)

    def test_unknown_remote_requester_is_listed(self):
        html = self.client.get("/follow-requests/").content.decode()
        self.assertIn("(node-b.example.com)", html)
        self.assertIn(f'value="{REMOTE_ID}"', html)

    def test_stored_remote_requester_shows_name(self):
        Author.objects.create(id=REMOTE_ID, username="remote-222",
                              display_name="Steph Remote")
        html = self.client.get("/follow-requests/").content.decode()
        self.assertIn("Steph Remote", html)
        self.assertIn("(node-b.example.com)", html)

    def test_approve_remote_requester(self):
        self.client.post("/follow-requests/approve/", {"follower_id": REMOTE_ID})
        self.assertTrue(Following.objects.get().accepted)

    def test_deny_remote_requester(self):
        self.client.post("/follow-requests/deny/", {"follower_id": REMOTE_ID})
        self.assertFalse(Following.objects.exists())
        
class RemoteProfileListTests(TestCase):
    """Remote authors appear in my followers, following and friends lists."""

    def setUp(self):
        self.lara = Author.objects.create_user(
            "lara", "pw", display_name="Lara", is_active=True)
        Following.objects.create(follower=REMOTE_ID, following=self.lara.id, accepted=True)
        Following.objects.create(follower=self.lara.id, following=REMOTE_ID, accepted=True)
        self.client.force_login(self.lara)

    def section(self, html, start, end):
        return html.split(f"<h2>{start}</h2>")[1].split(end)[0]

    def test_remote_author_in_all_three_lists(self):
        html = self.client.get(f"/authors/{self.lara.serial}/").content.decode()
        for heading, end in [("Friends", "<h2>Followers</h2>"),
                             ("Followers", "<h2>Following</h2>"),
                             ("Following", "</div>")]:
            with self.subTest(list=heading):
                self.assertIn("(node-b.example.com)", self.section(html, heading, end))
                
class NodeLabelTests(SimpleTestCase):
    """Remote authors are labelled with their node, shortened for Heroku apps"""
    
    def test_heroku_username_is_shortened(self):
        self.assertEqual(node_label("https://example-node-0123456789ab.herokuapp.com/api/authors/1"), "example-node")
    
    def test_other_hostnames_are_kept(self):
        self.assertEqual(node_label("https://node-b.example.com/api/authors/222"), "node-b.example.com")