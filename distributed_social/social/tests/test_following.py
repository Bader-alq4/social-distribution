from urllib.parse import quote

from django.test import TestCase

from social.models import Author, Following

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