from datetime import timedelta

from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone
from social.models import Entry, Following, Author, VisibilityType, ContentType
from urllib.parse import quote


PUBLIC = VisibilityType.PUBLIC
UNLISTED = VisibilityType.UNLISTED
FRIENDS = VisibilityType.FRIENDS
DELETED = VisibilityType.DELETED


class EntryStreamTests(TestCase):
    def setUp(self):
        # Create authors
        self.author_a = Author.objects.create_user(username="author_a", password="x", display_name="A", is_active=True)
        self.author_b = Author.objects.create_user(username="author_b", password="x", display_name="B", is_active=True)
        self.author_c = Author.objects.create_user(username="author_c", password="x", display_name="C", is_active=True)
        self.author_d = Author.objects.create_user(username="author_d", password="x", display_name="D", is_active=True)
        self.admin = Author.objects.create_user(username="admin", password="x", display_name="Admin", is_active=True, is_staff=True)

        # Set up follow graph: A and B are friends, C follows A
        Following.objects.create(follower=self.author_a.pk, following=self.author_b.pk, accepted=True)
        Following.objects.create(follower=self.author_b.pk, following=self.author_a.pk, accepted=True)
        Following.objects.create(follower=self.author_c.pk, following=self.author_a.pk, accepted=True)

        # One entry per visibility value, each with a distinct title
        self.entries = {}
        for visibility in [PUBLIC, UNLISTED, FRIENDS, DELETED]:
            self.entries[visibility] = Entry.objects.create(
                author=self.author_a.pk,
                title=f"A {visibility}",
                content="Test entry",
                contentType=ContentType.PLAIN,
                visibility=visibility,
            )

        self.client = Client()

    # Helpers
    def _serial(self, fqid):
        return fqid.rstrip('/').split('/')[-1]

    def _login_as(self, author):
        self.client.logout()
        if author is not None:
            self.client.force_login(author)

    def _get_stream(self, author, query=""):
        self._login_as(author)
        return self.client.get("/api/stream/" + query)

    def _visibilities_of(self, response):
        return {e["visibility"] for e in response.json()["entries"]}

    def _ids_of(self, response):
        return {e["id"] for e in response.json()["entries"]}

    def _context_ids(self, response):
        return {e.id for e in response.context["page_obj"]}

    # Tests for stream
    def test_stream_api_matrix(self):
        cases = [
            (self.author_a, {PUBLIC, UNLISTED, FRIENDS}),
            (self.author_b, {PUBLIC, UNLISTED, FRIENDS}),
            (self.author_c, {PUBLIC, UNLISTED}),           
            (self.author_d, {PUBLIC}),
            (None, {PUBLIC}),
            (self.admin, {PUBLIC}),  # admin follows nobody, and DELETED must not appear
        ]
        for requester, expected in cases:
            with self.subTest(requester=requester.username if requester else "anonymous"):
                response = self._get_stream(requester)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self._visibilities_of(response), expected)
    
    # Test stream excludes non-friends friends-only entries
    def test_stream_excludes_non_friend_friends_only(self):
        d_friends = Entry.objects.create(
            author=self.author_d.pk, title="D friends", content="x",
            contentType=ContentType.PLAIN, visibility=FRIENDS,
        )
        response = self._get_stream(self.author_b)
        self.assertNotIn(d_friends.id, self._ids_of(response))

    # Test pending follows grant nothing
    def test_pending_follow_grants_nothing(self):
        Following.objects.create(follower=self.author_d.pk, following=self.author_a.pk, accepted=False)
        response = self._get_stream(self.author_d)
        self.assertNotIn(self.entries[UNLISTED].id, self._ids_of(response))

    # Test stream order and pagination
    def test_stream_order_and_pagination(self):
        now = timezone.now()
        for i in range(12):
            Entry.objects.create(
                author=self.author_d.pk, title=f"D public {i}", content="x",
                contentType=ContentType.PLAIN, visibility=PUBLIC,
                published=now - timedelta(minutes=i),
            )
        page1 = self._get_stream(None, "?size=10&page=1").json()["entries"]
        page2 = self._get_stream(None, "?size=10&page=2").json()["entries"]

        self.assertEqual(len(page1), 10)
        published = [e["published"] for e in page1]
        self.assertEqual(published, sorted(published, reverse=True))
        self.assertEqual({e["id"] for e in page1} & {e["id"] for e in page2}, set())

    # Test stream bad size falls back
    def test_stream_bad_size_falls_back(self):
        for raw in ["0", "abc", "-1"]:
            with self.subTest(size=raw):
                response = self._get_stream(None, f"?size={raw}")
                self.assertEqual(response.status_code, 200)


    # Test stream page matches API
    def test_stream_page_matches_api(self):
        self._login_as(self.author_b)
        response = self.client.get(reverse("stream_page"))
        self.assertEqual(response.status_code, 200)
        self.assertIn(self.entries[FRIENDS].id, self._context_ids(response))

        self._login_as(self.author_d)
        response = self.client.get(reverse("stream_page"))
        self.assertNotIn(self.entries[FRIENDS].id, self._context_ids(response))

    # Test that stranger and anonymous stream includes public entries
    def test_stranger_and_anonymous_stream_includes_public(self):
        for requester in [self.author_d, None]:
            with self.subTest(requester=requester.username if requester else "anonymous"):
                ids = self._ids_of(self._get_stream(requester))
                self.assertIn(self.entries[PUBLIC].id, ids)
                self.assertNotIn(self.entries[UNLISTED].id, ids)
                self.assertNotIn(self.entries[FRIENDS].id, ids)

    # Test brand new author sees public
    def test_brand_new_author_sees_public(self):
        author_e = Author.objects.create_user(username="author_e", password="x", display_name="E", is_active=True)
        ids = self._ids_of(self._get_stream(author_e))
        self.assertIn(self.entries[PUBLIC].id, ids)

    # Test browse page public only for everyone
    def test_browse_page_public_only_for_everyone(self):
        d_public = Entry.objects.create(
            author=self.author_d.pk, title="D public", content="x",
            contentType=ContentType.PLAIN, visibility=PUBLIC,
        )
        Entry.objects.create(
            author=self.author_d.pk, title="D friends", content="x",
            contentType=ContentType.PLAIN, visibility=FRIENDS,
        )
        expected = {self.entries[PUBLIC].id, d_public.id}
        # B is A's friend, so this checks friendship doesn't leak FRIENDS entries into browse
        for requester in [None, self.author_b]:
            with self.subTest(requester=requester.username if requester else "anonymous"):
                self._login_as(requester)
                response = self.client.get(reverse("browse_page"))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self._context_ids(response), expected)

    # Test browse api bad size
    def test_browse_api_bad_size(self):
        response = self.client.get(reverse("entry_browse_page") + "?size=0")
        self.assertEqual(response.status_code, 200)

    # Test profile matrix
    def test_profile_matrix(self):
        cases = [
            (self.author_a, {PUBLIC, UNLISTED, FRIENDS}),
            (self.author_b, {PUBLIC, UNLISTED, FRIENDS}),
            (self.author_c, {PUBLIC, UNLISTED}),
            (self.author_d, {PUBLIC}),
            (None, {PUBLIC}),
            (self.admin, {PUBLIC, UNLISTED, FRIENDS}),
        ]
        url = reverse("authorprofile", args=[self._serial(self.author_a.pk)])
        for requester, expected in cases:
            with self.subTest(requester=requester.username if requester else "anonymous"):
                self._login_as(requester)
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual({e.visibility for e in response.context["entries"]}, expected)

    # Test staff owner has no delete button on deleted entry
    def test_staff_owner_has_no_delete_button_on_deleted_entry(self):
        self.author_a.is_staff = True
        self.author_a.save()
        self._login_as(self.author_a)

        author_serial = self._serial(self.author_a.pk)
        response = self.client.get(reverse("authorprofile", args=[author_serial]))
        delete_url = reverse("deleteentry", args=[author_serial, self._serial(self.entries[DELETED].id)])
        self.assertNotIn(delete_url, response.content.decode())

    def _image(self, visibility=PUBLIC):
        return Entry.objects.create(author=self.author_a.pk, title="pic", content="iVBORw0KGgo=",
                                    contentType=ContentType.PNG, visibility=visibility)

    def _detail_url(self, entry):
        return reverse("entry_detail_page", args=[self._serial(self.author_a.pk), self._serial(entry.id)])

    # image entries show their picture on the profile page, not just the title
    def test_profile_shows_image_entries(self):
        image = self._image()
        response = self.client.get(reverse("authorprofile", args=[self._serial(self.author_a.pk)]))
        self.assertContains(response, f'src="/api/entries/{quote(image.id, safe="")}/image"')

    # an image entry's page shows the CommonMark to embed it in another entry
    def test_image_page_shows_markdown_link(self):
        image = self._image()
        self.assertContains(self.client.get(self._detail_url(image)), f"]({image.id}/image)")

    # public and unlisted entry pages show a share link; friends-only pages don't
    def test_entry_page_share_link(self):
        self._login_as(self.author_a)
        for visibility, shown in ((PUBLIC, True), (UNLISTED, True), (FRIENDS, False)):
            with self.subTest(visibility=visibility):
                response = self.client.get(self._detail_url(self.entries[visibility]))
                self.assertEqual("Share link:" in response.content.decode(), shown)

