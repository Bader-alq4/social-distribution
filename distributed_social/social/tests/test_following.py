from urllib.parse import quote

from django.test import TestCase

from social.models import Author, Following
from social import follows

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
        
class NodeKnowsFollowsTests(TestCase):
    """Node knows my followers and who I am following."""
    def setUp(self):
        self.greg = Author.objects.create_user(
            "greg", "pw", display_name="Greg", is_active=True)
        self.lara = Author.objects.create_user(
            "lara", "pw", display_name="Lara", is_active=True)
        # Greg follows Lara, approved by Lara.
        Following.objects.create(
            follower=self.greg.id, following=self.lara.id, accepted=True)

    def url(self, owner, endpoint, other=None):
        url = f"/api/authors/{owner.serial}/{endpoint}/"
        if other is not None:
            url += quote(other.id, safe="") + "/"
        return url

    def test_followers_list(self):
        self.client.force_login(self.lara)
        response = self.client.get(self.url(self.lara, "followers"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["type"], "followers")
        self.assertEqual(response.data["followers"][0]["id"], self.greg.id)

    def test_following_list(self):
        self.client.force_login(self.greg)
        response = self.client.get(self.url(self.greg, "following"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["type"], "following")
        self.assertEqual(response.data["following"][0]["id"], self.lara.id)

    def test_is_follower(self):
        self.client.force_login(self.lara)
        response = self.client.get(self.url(self.lara, "followers", self.greg))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["id"], self.greg.id)

    def test_is_following(self):
        self.client.force_login(self.greg)
        response = self.client.get(self.url(self.greg, "following", self.lara))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["id"], self.lara.id)

    def test_not_following_is_404(self):
        self.client.force_login(self.lara)
        response = self.client.get(self.url(self.lara, "following", self.greg))
        self.assertEqual(response.status_code, 404)

    def test_pending_request_is_not_a_follower(self):
        Following.objects.all().update(accepted=False)
        self.client.force_login(self.lara)
        response = self.client.get(self.url(self.lara, "followers"))
        self.assertEqual(response.data["followers"], [])
        
class FriendsTests(TestCase):
    """Two authors are friends once both follow requests are approved"""
    def setUp(self):
        self.greg = Author.objects.create_user(
            "greg", "pw", display_name="Greg", is_active=True)
        self.lara = Author.objects.create_user(
            "lara", "pw", display_name="Lara", is_active=True)

    def url(self, owner, endpoint, other):
        return (f"/api/authors/{owner.serial}/{endpoint}/"
                + quote(other.id, safe="") + "/")

    def follow_and_approve(self, who, target):
        """who follows target through the API, and target approves."""
        self.client.force_login(who)
        self.client.put(self.url(who, "following", target))
        self.client.force_login(target)
        self.client.put(self.url(target, "followers", who))

    def test_friends_after_both_approve(self):
        self.follow_and_approve(self.greg, self.lara)
        self.follow_and_approve(self.lara, self.greg)
        self.assertTrue(follows.are_friends(self.greg.id, self.lara.id))
        self.assertEqual(list(follows.friends(self.greg.id)), [self.lara.id])
        self.assertEqual(list(follows.friends(self.lara.id)), [self.greg.id])

    def test_one_way_follow_is_not_friends(self):
        self.follow_and_approve(self.greg, self.lara)
        self.assertFalse(follows.are_friends(self.greg.id, self.lara.id))
        self.assertEqual(list(follows.friends(self.greg.id)), [])

    def test_pending_request_is_not_friends(self):
        self.follow_and_approve(self.greg, self.lara)
        # Lara asks to follow Greg, but Greg hasn't approved yet.
        self.client.force_login(self.lara)
        self.client.put(self.url(self.lara, "following", self.greg))
        self.assertFalse(follows.are_friends(self.greg.id, self.lara.id))
        
class UnfriendTests(TestCase):
    """unfollowing a friend ends the friendship."""

    def setUp(self):
        self.greg = Author.objects.create_user(
            "greg", "pw", display_name="Greg", is_active=True)
        self.lara = Author.objects.create_user(
            "lara", "pw", display_name="Lara", is_active=True)
        # Greg and Lara are friends: each follows the other, approved.
        Following.objects.create(
            follower=self.greg.id, following=self.lara.id, accepted=True)
        Following.objects.create(
            follower=self.lara.id, following=self.greg.id, accepted=True)

    def url(self, owner, endpoint, other):
        return (f"/api/authors/{owner.serial}/{endpoint}/"
                + quote(other.id, safe="") + "/")

    def test_unfollow_ends_friendship(self):
        self.assertTrue(follows.are_friends(self.greg.id, self.lara.id))
        self.client.force_login(self.greg)
        response = self.client.delete(
            self.url(self.greg, "following", self.lara))
        self.assertEqual(response.status_code, 204)
        self.assertFalse(follows.are_friends(self.greg.id, self.lara.id))
        self.assertEqual(list(follows.friends(self.lara.id)), [])

    def test_unfollow_keeps_other_direction(self):
        self.client.force_login(self.greg)
        self.client.delete(self.url(self.greg, "following", self.lara))
        # Greg no longer follows Lara...
        response = self.client.get(self.url(self.greg, "following", self.lara))
        self.assertEqual(response.status_code, 404)
        # ...but Lara still follows Greg.
        self.client.force_login(self.lara)
        response = self.client.get(self.url(self.lara, "following", self.greg))
        self.assertEqual(response.status_code, 200)
