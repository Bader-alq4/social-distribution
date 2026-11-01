from django.test import TestCase

from social.models import Author, Following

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
        self.client.post(f"/follow-requests/{self.greg.serial}/approve/")
        self.assertTrue(Following.objects.get().accepted)
        self.assertIn("No follow requests.", self.page("/follow-requests/"))

    def test_requests_page_deny(self):
        """requests can be denied."""
        Following.objects.create(follower=self.greg.id, following=self.lara.id)
        self.client.force_login(self.lara)
        self.client.post(f"/follow-requests/{self.greg.serial}/deny/")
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