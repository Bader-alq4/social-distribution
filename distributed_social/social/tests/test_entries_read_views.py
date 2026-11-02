import base64
import json
from django.test import TestCase, Client
from social.models import Entry, Following, Author, VisibilityType, ContentType


class EntryReadViewTests(TestCase):
    def setUp(self):
        # Create authors 
        self.author_a = Author.objects.create_user(username="author_a", password="x", display_name="A", is_active=True)
        self.author_b = Author.objects.create_user(username="author_b", password="x", display_name="B", is_active=True)
        self.author_c = Author.objects.create_user(username="author_c", password="x", display_name="C", is_active=True)
        self.author_d = Author.objects.create_user(username="author_d", password="x", display_name="D", is_active=True)
        self.admin = Author.objects.create_user(username="admin", password="x", display_name="Admin", is_active=True, is_staff=True)

        # Set up follow graph
        Following.objects.create(follower=self.author_a.pk, following=self.author_b.pk, accepted=True)
        Following.objects.create(follower=self.author_b.pk, following=self.author_a.pk, accepted=True)
        Following.objects.create(follower=self.author_c.pk, following=self.author_a.pk, accepted=True)

        # One entry per visibility value
        self.entries = {}
        for visibility in [
            VisibilityType.PUBLIC,
            VisibilityType.UNLISTED,
            VisibilityType.FRIENDS,
            VisibilityType.DELETED,
        ]:
            self.entries[visibility] = Entry.objects.create(
                author=self.author_a.pk,
                title="Test",
                content="Test entry",
                contentType=ContentType.PLAIN,
                visibility=visibility,
            )

        # One image entry
        self.image_bytes = b"fake-image-data"
        self.image_entry = Entry.objects.create(
            author=self.author_a.pk,
            title="Test image",
            content=base64.b64encode(self.image_bytes).decode(),
            contentType=ContentType.PNG,
            visibility=VisibilityType.PUBLIC,
        )

        self.client = Client()

    # URL helpers
    def _author_serial(self, author):
        return author.pk.rstrip('/').split('/')[-1]

    def _entry_serial(self, entry):
        return entry.pk.rstrip('/').split('/')[-1]

    def _detail_url(self, author, entry):
        return f"/api/authors/{self._author_serial(author)}/entries/{self._entry_serial(entry)}"

    def _list_url(self, author):
        return f"/api/authors/{self._author_serial(author)}/entries/"

    def _image_url(self, author, entry):
        return f"/api/authors/{self._author_serial(author)}/entries/{self._entry_serial(entry)}/image"

    def _browse_url(self):
        return "/api/entries/"
    
    def _page_url(self, author, entry):
        return f"/authors/{self._author_serial(author)}/entries/{self._entry_serial(entry)}/"


    # Test Entry Detail
    def test_entry_detail_visibility_matrix(self):
        cases = [
            (self.author_a, {"PUBLIC", "UNLISTED", "FRIENDS"}),
            (self.author_b, {"PUBLIC", "UNLISTED", "FRIENDS"}),
            (self.author_c, {"PUBLIC", "UNLISTED"}),
            (self.author_d, {"PUBLIC", "UNLISTED"}),
            (None,          {"PUBLIC", "UNLISTED"}),
            (self.admin,    {"PUBLIC", "UNLISTED", "FRIENDS", "DELETED"}),
        ]

        for requester, expected_visible in cases:
            for visibility, entry in self.entries.items():
                with self.subTest(requester=requester, visibility=visibility):
                    if requester is not None:
                        self.client.force_login(requester)
                    else:
                        self.client.logout()

                    response = self.client.get(self._detail_url(self.author_a, entry))
                    expected_status = 200 if visibility in expected_visible else 404
                    self.assertEqual(
                        response.status_code, expected_status,
                        f"requester={requester}, visibility={visibility}: expected {expected_status}, got {response.status_code}"
                    )
                    if expected_status == 200:
                        self.assertEqual(response.json()["id"], entry.pk)
                        self.assertEqual(response.json()["type"], "entry")

    # Test Entry Detail, nonexistent entry
    def test_entry_detail_nonexistent_returns_404(self):
        self.client.force_login(self.author_a)
        response = self.client.get(f"/api/authors/{self._author_serial(self.author_a)}/entries/not-a-real-uuid")
        self.assertEqual(response.status_code, 404)

    # Test Entry List, respects visible_to() per requester
    def test_entry_list_filters_by_requester(self):
        cases = [
            (self.author_a, {"PUBLIC", "UNLISTED", "FRIENDS"}),
            (self.author_b, {"PUBLIC", "UNLISTED", "FRIENDS"}),
            (self.author_c, {"PUBLIC", "UNLISTED"}),
            (self.author_d, {"PUBLIC"}),
            (None,          {"PUBLIC"}),
            (self.admin,    {"PUBLIC", "UNLISTED", "FRIENDS", "DELETED"}),
        ]

        for requester, expected_visible in cases:
            with self.subTest(requester=requester):
                if requester is not None:
                    self.client.force_login(requester)
                else:
                    self.client.logout()

                response = self.client.get(self._list_url(self.author_a))
                self.assertEqual(response.status_code, 200)
                returned_visibilities = {e["visibility"] for e in response.json()["entries"]}
                self.assertEqual(returned_visibilities, expected_visible)

    # Test Entry List, pagination actually slices the results
    def test_entry_list_pagination(self):
        for i in range(15):
            Entry.objects.create(
                author=self.author_a.pk,
                title=f"Public {i}",
                content="content",
                contentType=ContentType.PLAIN,
                visibility=VisibilityType.PUBLIC,
            )

        self.client.logout()
        page_1 = self.client.get(self._list_url(self.author_a) + "?size=10&page=1")
        page_2 = self.client.get(self._list_url(self.author_a) + "?size=10&page=2")

        self.assertEqual(len(page_1.json()["entries"]), 10)
        self.assertGreaterEqual(len(page_2.json()["entries"]), 1)

        page_1_ids = {e["id"] for e in page_1.json()["entries"]}
        page_2_ids = {e["id"] for e in page_2.json()["entries"]}
        self.assertEqual(page_1_ids.intersection(page_2_ids), set())

    # Test Entry Browse, combines public entries from every author and never shows non-PUBLIC ones
    def test_entry_browse_aggregates_authors_and_excludes_non_public(self):
        d_entries = {}
        for visibility in [VisibilityType.PUBLIC, VisibilityType.UNLISTED, VisibilityType.FRIENDS]:
            d_entries[visibility] = Entry.objects.create(
                author=self.author_d.pk,
                title=f"D {visibility}",
                content="Test entry",
                contentType=ContentType.PLAIN,
                visibility=visibility,
            )

        self.client.force_login(self.author_c)  # c is a follower of a, would see UNLISTED via entry_list
        response = self.client.get(self._browse_url())
        self.assertEqual(response.status_code, 200)
        data = response.json()["entries"]

        self.assertEqual({e["author"]["id"] for e in data}, {self.author_a.pk, self.author_d.pk})
        self.assertTrue(all(e["visibility"] == "PUBLIC" for e in data))
        ids = {e["id"] for e in data}
        self.assertNotIn(d_entries[VisibilityType.UNLISTED].id, ids)
        self.assertNotIn(d_entries[VisibilityType.FRIENDS].id, ids)
        self.assertNotIn(self.entries[VisibilityType.DELETED].id, ids)


    # Test Entry Image, returns raw bytes with the correct Content-Type
    def test_entry_image_returns_raw_bytes(self):
        self.client.logout()
        response = self.client.get(self._image_url(self.author_a, self.image_entry))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertEqual(response.content, self.image_bytes)

    # Test Entry Image, non-image entry returns 404
    def test_entry_image_rejects_non_image_entry(self):
        text_entry = self.entries[VisibilityType.PUBLIC]
        self.client.logout()
        response = self.client.get(self._image_url(self.author_a, text_entry))
        self.assertEqual(response.status_code, 404)

    # Test Entry Image, same visibility rules as entry_detail apply
    def test_entry_image_respects_visibility(self):
        friends_image = Entry.objects.create(
            author=self.author_a.pk,
            title="Friends image",
            content=base64.b64encode(self.image_bytes).decode(),
            contentType=ContentType.PNG,
            visibility=VisibilityType.FRIENDS,
        )

        self.client.force_login(self.author_d)  # stranger
        response = self.client.get(self._image_url(self.author_a, friends_image))
        self.assertEqual(response.status_code, 404)

        self.client.force_login(self.author_b)  # mutual friend
        response = self.client.get(self._image_url(self.author_a, friends_image))
        self.assertEqual(response.status_code, 200)

    # Test CommonMark, an entry can embed an image hosted on this node
    def test_markdown_entry_embeds_hosted_image(self):
        image_url = self._image_url(self.author_a, self.image_entry)
        markdown_entry = Entry.objects.create(
            author=self.author_a.pk,
            title="Markdown with image",
            content=f"![picture]({image_url})",
            contentType=ContentType.MARKDOWN,
            visibility=VisibilityType.PUBLIC,
        )

        self.client.logout()
        response = self.client.get(self._page_url(self.author_a, markdown_entry))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'src="{image_url}"')

        # the embedded link must actually serve the image
        image_response = self.client.get(image_url)
        self.assertEqual(image_response.status_code, 200)
        self.assertEqual(image_response["Content-Type"], "image/png")

    # Test CommonMark, scripts and event handlers are stripped before rendering
    def test_markdown_entry_is_sanitized(self):
        markdown_entry = Entry.objects.create(
            author=self.author_a.pk,
            title="Unsafe markdown",
            content='<script>alert(1)</script>\n\n<img src="x" onerror="alert(1)">',
            contentType=ContentType.MARKDOWN,
            visibility=VisibilityType.PUBLIC,
        )

        self.client.logout()
        response = self.client.get(self._page_url(self.author_a, markdown_entry))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "<script>alert")
        self.assertNotContains(response, "onerror")

    # Test Entry Image, embedding a friends-only image in a public entry doesn't expose it
    def test_public_entry_cannot_leak_friends_only_image(self):
        friends_image = Entry.objects.create(
            author=self.author_a.pk,
            title="Friends image",
            content=base64.b64encode(self.image_bytes).decode(),
            contentType=ContentType.PNG,
            visibility=VisibilityType.FRIENDS,
        )
        friends_image_url = self._image_url(self.author_a, friends_image)
        markdown_entry = Entry.objects.create(
            author=self.author_a.pk,
            title="Public post embedding a friends-only image",
            content=f"![secret]({friends_image_url})",
            contentType=ContentType.MARKDOWN,
            visibility=VisibilityType.PUBLIC,
        )

        self.client.force_login(self.author_d)  # stranger can read the post but not the image
        self.assertEqual(self.client.get(self._page_url(self.author_a, markdown_entry)).status_code, 200)
        self.assertEqual(self.client.get(friends_image_url).status_code, 404)

        self.client.force_login(self.author_b)  # mutual friend can see the image
        self.assertEqual(self.client.get(friends_image_url).status_code, 200)

    
    # Test Entry Detail Page, the shareable HTML link follows the same matrix as the API
    def test_entry_detail_page_visibility_matrix(self):
        cases = [
            (self.author_a, {"PUBLIC", "UNLISTED", "FRIENDS"}),
            (self.author_b, {"PUBLIC", "UNLISTED", "FRIENDS"}),
            (self.author_c, {"PUBLIC", "UNLISTED"}),
            (self.author_d, {"PUBLIC", "UNLISTED"}),
            (None,          {"PUBLIC", "UNLISTED"}),
            (self.admin,    {"PUBLIC", "UNLISTED", "FRIENDS", "DELETED"}),
        ]

        for requester, expected_visible in cases:
            for visibility, entry in self.entries.items():
                with self.subTest(requester=requester, visibility=visibility):
                    if requester is not None:
                        self.client.force_login(requester)
                    else:
                        self.client.logout()

                    response = self.client.get(self._page_url(self.author_a, entry))
                    expected_status = 200 if visibility in expected_visible else 404
                    self.assertEqual(
                        response.status_code, expected_status,
                        f"requester={requester}, visibility={visibility}: expected {expected_status}, got {response.status_code}"
                    )

    # Test Entry Image, unlisted images open for anyone with the link and deleted images only for admin
    def test_entry_image_unlisted_and_deleted_matrix(self):
        images = {}
        for visibility in [VisibilityType.UNLISTED, VisibilityType.DELETED]:
            images[visibility] = Entry.objects.create(
                author=self.author_a.pk,
                title=f"Image {visibility}",
                content=base64.b64encode(self.image_bytes).decode(),
                contentType=ContentType.PNG,
                visibility=visibility,
            )

        cases = [
            (None,          {"UNLISTED"}),
            (self.author_d, {"UNLISTED"}),
            (self.author_c, {"UNLISTED"}),
            (self.author_a, {"UNLISTED"}),
            (self.admin,    {"UNLISTED", "DELETED"}),
        ]

        for requester, expected_visible in cases:
            for visibility, entry in images.items():
                with self.subTest(requester=requester, visibility=visibility):
                    if requester is not None:
                        self.client.force_login(requester)
                    else:
                        self.client.logout()

                    response = self.client.get(self._image_url(self.author_a, entry))
                    expected_status = 200 if visibility in expected_visible else 404
                    self.assertEqual(
                        response.status_code, expected_status,
                        f"requester={requester}, visibility={visibility}: expected {expected_status}, got {response.status_code}"
                    )

    # Test Stream, opening an unlisted link doesn't add that entry to a non-follower's stream
    def test_opening_unlisted_link_does_not_add_it_to_stream(self):
        d_unlisted = Entry.objects.create(
            author=self.author_d.pk,
            title="D unlisted",
            content="Test entry",
            contentType=ContentType.PLAIN,
            visibility=VisibilityType.UNLISTED,
        )

        self.client.force_login(self.author_c)  # c follows a, not d
        response = self.client.get(self._detail_url(self.author_d, d_unlisted))
        self.assertEqual(response.status_code, 200)

        stream_ids = {e["id"] for e in self.client.get("/api/stream/").json()["entries"]}
        self.assertNotIn(d_unlisted.id, stream_ids)
        self.assertIn(self.entries[VisibilityType.UNLISTED].id, stream_ids)

    # Test Entry Update, the same link still works after editing an entry from public to unlisted
    def test_share_link_survives_edit_to_unlisted(self):
        entry = self.entries[VisibilityType.PUBLIC]
        url = self._detail_url(self.author_a, entry)

        self.client.force_login(self.author_a)
        response = self.client.put(url, data=json.dumps({
            "title": "Edited",
            "description": "",
            "contentType": "text/plain",
            "content": "Edited entry",
            "visibility": "UNLISTED",
        }), content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], entry.pk)

        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(self._page_url(self.author_a, entry)).status_code, 200)

        # unlisted should never surface in the public browse feed
        browse_ids = {e["id"] for e in self.client.get(self._browse_url()).json()["entries"]}
        self.assertNotIn(entry.pk, browse_ids)

    # Test Entry Detail, a superuser without is_staff still counts as admin for deleted entries
    def test_superuser_without_staff_can_read_deleted(self):
        superuser = Author.objects.create_user(
            username="superuser", password="x", display_name="Superuser", is_active=True, is_superuser=True
        )
        deleted = self.entries[VisibilityType.DELETED]

        self.client.force_login(superuser)
        self.assertEqual(self.client.get(self._detail_url(self.author_a, deleted)).status_code, 200)
        self.assertEqual(self.client.get(self._page_url(self.author_a, deleted)).status_code, 200)

    # Test Entry Browse, admin rights don't pull deleted or unlisted entries into browse
    def test_browse_as_admin_is_still_public_only(self):
        self.client.force_login(self.admin)
        response = self.client.get(self._browse_url())
        self.assertEqual(response.status_code, 200)
        data = response.json()["entries"]

        self.assertTrue(all(e["visibility"] == "PUBLIC" for e in data))
        ids = {e["id"] for e in data}
        self.assertNotIn(self.entries[VisibilityType.DELETED].id, ids)
        self.assertNotIn(self.entries[VisibilityType.UNLISTED].id, ids)
