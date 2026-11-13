import uuid
from urllib.parse import quote

from django.test import TestCase, Client
from django.urls import reverse
from social.models import Entry, Following, Author, VisibilityType, ContentType


PUBLIC = VisibilityType.PUBLIC
UNLISTED = VisibilityType.UNLISTED
FRIENDS = VisibilityType.FRIENDS
DELETED = VisibilityType.DELETED


class EntryFqidLookupTests(TestCase):
    """GET /api/entries/{ENTRY_FQID}: same visibility rules as the serial endpoint."""

    def setUp(self):
        # Create authors
        self.author_a = Author.objects.create_user(username="author_a", password="x", display_name="A", is_active=True)
        self.author_b = Author.objects.create_user(username="author_b", password="x", display_name="B", is_active=True)
        self.author_c = Author.objects.create_user(username="author_c", password="x", display_name="C", is_active=True)
        self.author_d = Author.objects.create_user(username="author_d", password="x", display_name="D", is_active=True)
        self.admin = Author.objects.create_user(username="admin", password="x", display_name="Admin", is_active=True, is_staff=True)

        # Set up follow graph: A and B are friends, C follows A, D is a stranger
        Following.objects.create(follower=self.author_a.pk, following=self.author_b.pk, accepted=True)
        Following.objects.create(follower=self.author_b.pk, following=self.author_a.pk, accepted=True)
        Following.objects.create(follower=self.author_c.pk, following=self.author_a.pk, accepted=True)

        # One entry per visibility value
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
    def _fqid_url(self, fqid):
        # spec: ENTRY_FQID is the percent-encoded full URL of the entry
        return "/api/entries/" + quote(fqid, safe="")

    def _login_as(self, author):
        self.client.logout()
        if author is not None:
            self.client.force_login(author)

    def _serial_url(self, entry):
        return reverse("entry_detail", args=[self.author_a.serial, entry.id.rsplit("/", 1)[1]])

    # Test successful retrieval
    def test_fqid_returns_entry_as_json(self):
        entry = self.entries[PUBLIC]
        response = self.client.get(self._fqid_url(entry.id))

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("application/json"))
        data = response.json()
        self.assertEqual(data["type"], "entry")
        self.assertEqual(data["id"], entry.id)
        self.assertEqual(data["title"], entry.title)
        self.assertEqual(data["author"]["id"], self.author_a.pk)

    # Test same JSON as the serial endpoint, so both lookups are interchangeable
    def test_fqid_matches_serial_endpoint(self):
        self._login_as(self.author_a)
        for visibility in [PUBLIC, UNLISTED, FRIENDS]:
            with self.subTest(visibility=visibility):
                entry = self.entries[visibility]
                by_fqid = self.client.get(self._fqid_url(entry.id))
                by_serial = self.client.get(self._serial_url(entry))
                self.assertEqual(by_fqid.status_code, 200)
                self.assertEqual(by_fqid.json(), by_serial.json())

    # Test unencoded FQID and a trailing slash are tolerated
    def test_fqid_unencoded_and_trailing_slash_accepted(self):
        entry = self.entries[PUBLIC]
        for url in [
            "/api/entries/" + entry.id,
            self._fqid_url(entry.id) + "/",
            self._fqid_url(entry.id + "/"),
        ]:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["id"], entry.id)

    # Test access restrictions match the visibility matrix
    def test_fqid_visibility_matrix(self):
        cases = [
            (self.author_a, {PUBLIC, UNLISTED, FRIENDS}),           # author
            (self.author_b, {PUBLIC, UNLISTED, FRIENDS}),           # friend
            (self.author_c, {PUBLIC, UNLISTED}),                    # follower
            (self.author_d, {PUBLIC, UNLISTED}),                    # stranger with the link
            (None,          {PUBLIC, UNLISTED}),                    # anonymous with the link
            (self.admin,    {PUBLIC, UNLISTED, FRIENDS, DELETED}),  # node admin
        ]
        for requester, expected_visible in cases:
            self._login_as(requester)
            for visibility, entry in self.entries.items():
                with self.subTest(requester=requester.username if requester else "anonymous", visibility=visibility):
                    response = self.client.get(self._fqid_url(entry.id))
                    expected_status = 200 if visibility in expected_visible else 404
                    self.assertEqual(response.status_code, expected_status)
                    if expected_status == 200:
                        self.assertEqual(response.json()["id"], entry.id)

    # Test friends-only entries never leak to non-friends
    def test_fqid_friends_only_hidden_from_non_friends(self):
        entry = self.entries[FRIENDS]
        for requester in [self.author_c, self.author_d, None]:
            with self.subTest(requester=requester.username if requester else "anonymous"):
                self._login_as(requester)
                response = self.client.get(self._fqid_url(entry.id))
                self.assertEqual(response.status_code, 404)
                self.assertNotIn(entry.title, response.content.decode())

    # Test deleted entries are hidden even from their own author
    def test_fqid_deleted_hidden_from_owner(self):
        self._login_as(self.author_a)
        response = self.client.get(self._fqid_url(self.entries[DELETED].id))
        self.assertEqual(response.status_code, 404)

    # Test missing entries
    def test_fqid_missing_entry_returns_404(self):
        missing = self.author_a.pk + "/entries/" + str(uuid.uuid4())
        for url in [self._fqid_url(missing), "/api/entries/not-a-url"]:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 404)

    # Test a hidden entry looks exactly like a missing one, so existence isn't revealed
    def test_fqid_missing_and_hidden_are_indistinguishable(self):
        self._login_as(self.author_d)
        hidden = self.client.get(self._fqid_url(self.entries[FRIENDS].id))
        missing = self.client.get(self._fqid_url(self.author_a.pk + "/entries/" + str(uuid.uuid4())))

        self.assertEqual(hidden.status_code, missing.status_code)
        self.assertEqual(hidden.content, missing.content)

    # Test only GET is allowed, even for the author
    def test_fqid_write_methods_not_allowed(self):
        self._login_as(self.author_a)
        url = self._fqid_url(self.entries[PUBLIC].id)
        for method in ["post", "put", "delete"]:
            with self.subTest(method=method):
                response = getattr(self.client, method)(url)
                self.assertEqual(response.status_code, 405)
        self.entries[PUBLIC].refresh_from_db()
        self.assertEqual(self.entries[PUBLIC].visibility, PUBLIC)

    # Test the new catch-all route doesn't swallow the existing comments route
    def test_fqid_route_does_not_shadow_comments(self):
        self._login_as(self.author_a)
        response = self.client.get(self._fqid_url(self.entries[PUBLIC].id) + "/comments/")
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), list)

    # Test the browse route at /api/entries/ still works
    def test_browse_route_unaffected(self):
        response = self.client.get("/api/entries/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("entries", response.json())
