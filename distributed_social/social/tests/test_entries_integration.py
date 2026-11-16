from urllib.parse import urlparse
from django.urls import reverse
from rest_framework.test import APITestCase
from rest_framework import status

from social.models import Author, VisibilityType, ContentType
from social import follows


class EntryIntegrationTests(APITestCase):
    def setUp(self):
        # Create authors
        self.owner = Author.objects.create_user(username="owner", password="x", display_name="Owner", is_active=True)
        self.friend = Author.objects.create_user(username="friend", password="x", display_name="Friend", is_active=True)
        self.follower = Author.objects.create_user(username="follower", password="x", display_name="Follower", is_active=True)
        self.stranger = Author.objects.create_user(username="stranger", password="x", display_name="Stranger", is_active=True)
        self.admin = Author.objects.create_user(username="admin", password="x", display_name="Admin", is_active=True, is_staff=True)

        # owner <-> friend: mutual accepted follow
        follows.request_follow(self.friend.id, self.owner.id)
        follows.accept_follower(self.owner.id, self.friend.id)
        follows.request_follow(self.owner.id, self.friend.id)
        follows.accept_follower(self.friend.id, self.owner.id)

        # follower -> owner: one-directional accepted follow, not reciprocated
        follows.request_follow(self.follower.id, self.owner.id)
        follows.accept_follower(self.owner.id, self.follower.id)

        self.list_url = reverse("entry_list", kwargs={"author_serial": self.owner.serial})

    # Helpers
    def _entry_payload(self, visibility):
        return {
            "title": "Integration Test Entry",
            "description": "",
            "content": "Hello from the integration test.",
            "contentType": ContentType.PLAIN,
            "visibility": visibility,
        }

    def _create_entry_as_owner(self, visibility):
        self.client.force_login(self.owner)
        response = self.client.post(self.list_url, self._entry_payload(visibility), format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.client.logout()
        entry_fqid = response.data["id"]
        return entry_fqid.rstrip("/").split("/")[-1]

    def _detail_url(self, entry_serial):
        return reverse(
            "entry_detail",
            kwargs={"author_serial": self.owner.serial, "entry_serial": entry_serial},
        )

    def _get_as(self, user, entry_serial):
        if user is not None:
            self.client.force_login(user)
        response = self.client.get(self._detail_url(entry_serial))
        if user is not None:
            self.client.logout()
        return response

    # Test Create + Read: PUBLIC
    def test_public_entry_visible_to_everyone(self):
        entry_serial = self._create_entry_as_owner(VisibilityType.PUBLIC)

        for user in [self.owner, self.friend, self.follower, self.stranger, self.admin, None]:
            with self.subTest(requester=user):
                response = self._get_as(user, entry_serial)
                self.assertEqual(response.status_code, status.HTTP_200_OK)

    # Test Create + Read: UNLISTED
    def test_unlisted_entry_visible_to_everyone_but_excluded_from_browse(self):
        entry_serial = self._create_entry_as_owner(VisibilityType.UNLISTED)

        for user in [self.owner, self.friend, self.follower, self.stranger, self.admin, None]:
            with self.subTest(requester=user):
                response = self._get_as(user, entry_serial)
                self.assertEqual(response.status_code, status.HTTP_200_OK)

        # unlisted should never surface in the public browse feed
        browse_response = self.client.get(reverse("entry_browse_page"))
        returned_serials = [
            fqid.rstrip("/").split("/")[-1] for fqid in [e["id"] for e in browse_response.data["entries"]]
        ]
        self.assertNotIn(entry_serial, returned_serials)

    # Test Create + Read: FRIENDS
    def test_friends_only_entry_visible_to_owner_friend_and_admin_only(self):
        entry_serial = self._create_entry_as_owner(VisibilityType.FRIENDS)

        allowed = [self.owner, self.friend, self.admin]
        denied = [self.follower, self.stranger, None]

        for user in allowed:
            with self.subTest(requester=user):
                response = self._get_as(user, entry_serial)
                self.assertEqual(response.status_code, status.HTTP_200_OK)

        for user in denied:
            with self.subTest(requester=user):
                response = self._get_as(user, entry_serial)
                self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    # Test Delete then Read: DELETED
    def test_deleted_entry_not_visible_even_to_owner(self):
        entry_serial = self._create_entry_as_owner(VisibilityType.PUBLIC)

        self.client.force_login(self.owner)
        response = self.client.delete(self._detail_url(entry_serial))
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.client.logout()

        for user in [self.owner, self.friend, self.follower, self.stranger, None]:
            with self.subTest(requester=user):
                response = self._get_as(user, entry_serial)
                self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

        # admins can't see it through the API either; they use the Django admin
        response = self._get_as(self.admin, entry_serial)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


    # Test Response Shape
    def test_entry_read_shape_matches_entry_read_serializer(self):
        entry_serial = self._create_entry_as_owner(VisibilityType.PUBLIC)

        response = self._get_as(self.owner, entry_serial)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("title", response.data)
        self.assertIn("type", response.data)
        self.assertIn("web", response.data)

    # Test Share Link: the web link of a PUBLIC or UNLISTED entry opens for anyone holding it
    def test_web_link_opens_entry_page_for_anyone(self):
        for visibility in [VisibilityType.PUBLIC, VisibilityType.UNLISTED]:
            with self.subTest(visibility=visibility):
                entry_serial = self._create_entry_as_owner(visibility)
                web_url = self._get_as(None, entry_serial).data["web"]

                response = self.client.get(urlparse(web_url).path, follow=True)
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assertContains(response, "Integration Test Entry")

    # Test Share Link: a FRIENDS entry's link doesn't open for a stranger
    def test_web_link_of_friends_entry_is_hidden_from_stranger(self):
        entry_serial = self._create_entry_as_owner(VisibilityType.FRIENDS)
        web_url = self._get_as(self.owner, entry_serial).data["web"]

        self.client.force_login(self.stranger)
        response = self.client.get(urlparse(web_url).path, follow=True)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
