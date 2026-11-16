from django.test import TestCase
from django.urls import reverse
from social.models import Entry, Following, Author, VisibilityType, ContentType
from social.visibility import can_view_entry, visible_to


class EntryVisibilityTests(TestCase):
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
        
        self.entries = {}

        for visibility in [
            VisibilityType.PUBLIC,
            VisibilityType.UNLISTED,
            VisibilityType.FRIENDS,
            VisibilityType.DELETED
        ]:
            self.entries[visibility] = Entry.objects.create(
                author=self.author_a.pk,
                title="Test",
                content="Test entry",
                contentType=ContentType.PLAIN,
                visibility=visibility,
            )

    # Test View Entry
    def test_can_view_entry_matrix(self):
        cases = [
            (self.author_a, False, {"PUBLIC", "UNLISTED", "FRIENDS"}),
            (self.author_b, False, {"PUBLIC", "UNLISTED", "FRIENDS"}),
            (self.author_c, False, {"PUBLIC", "UNLISTED"}),
            (self.author_d, False, {"PUBLIC", "UNLISTED"}),
            (None,          False, {"PUBLIC", "UNLISTED"}),
            (self.admin,    True,  {"PUBLIC", "UNLISTED", "FRIENDS"}),
        ]

        for requester, is_admin, expected_visibile in cases:
            for visibility, entry in self.entries.items():
                with self.subTest(requester=requester, visibility=visibility):
                    expected = visibility in expected_visibile
                    actual = can_view_entry(requester, entry, is_admin)
                    self.assertEqual(expected, actual, f"requester={requester}, visibility={visibility}: expected {expected}, got {actual}")

    # Test Visible To
    def _visible_visibilities(self, requester, is_admin):
        qs = visible_to(Entry.objects.filter(author=self.author_a.pk), requester, is_admin)
        return set(qs.values_list("visibility", flat=True))

    def test_visible_to_stranger(self):
        self.assertEqual(self._visible_visibilities(self.author_d, False), {"PUBLIC"})
        
    def test_visible_to_anonymous(self):
        self.assertEqual(self._visible_visibilities(None, False), {"PUBLIC"})

    def test_visible_to_follower(self):
        self.assertEqual(self._visible_visibilities(self.author_c, False), {"PUBLIC", "UNLISTED"})

    def test_visible_to_friend(self):
        self.assertEqual(self._visible_visibilities(self.author_b, False), {"PUBLIC", "UNLISTED", "FRIENDS"})

    def test_visible_to_author(self):
        self.assertEqual(self._visible_visibilities(self.author_a, False), {"PUBLIC", "UNLISTED", "FRIENDS"})

    def test_visible_to_admin(self):
        self.assertEqual(
            self._visible_visibilities(self.author_d, True),
            {"PUBLIC", "UNLISTED", "FRIENDS"},
        )

class DeletedEntryAdminTests(TestCase):

# a deleted entry stays in the database and the admin can still see it in the Django admin
    def test_admin_site_lists_deleted_entries(self):
        admin = Author.objects.create_user(username="admin", password="x", is_active=True, is_staff=True, is_superuser=True)
        author = Author.objects.create_user(username="author", password="x", is_active=True)
        entry = Entry.objects.create(author=author.pk, title="gone", content="x", contentType=ContentType.PLAIN, visibility=VisibilityType.DELETED)
        self.client.force_login(admin)
        response = self.client.get(reverse("admin:social_entry_changelist"))
        self.assertEqual(response.status_code, 200)
        self.assertIn(entry, response.context["cl"].queryset)
