from django.test import Client, TestCase
from django.urls import reverse

from social.models import Author


class ProfilePermissionsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = Author.objects.create_user(
            username='owner', display_name='Owner', password='test-password',
            is_active=True,
        )
        cls.other = Author.objects.create_user(
            username='other', display_name='Other', password='test-password',
            is_active=True,
        )

    def setUp(self):
        self.edit_url = reverse('editprofile', args=[self.owner.serial])
        self.update_url = reverse('api_editprofile', args=[self.owner.serial])
        self.profile_url = reverse('authorprofile', args=[self.owner.serial])
        self.payload = {
            'display_name': 'Updated', 'description': 'New description',
            'profile_image': '', 'github': '',
        }

    def test_anonymous_cannot_edit_but_can_read_public_profile(self):
        response = self.client.get(self.edit_url)
        self.assertRedirects(response, reverse('login') + '?next=' + self.edit_url)
        self.assertEqual(self.client.post(self.update_url, self.payload).status_code, 403)
        self.assertNotContains(self.client.get(self.profile_url), 'Edit Profile')
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.display_name, 'Owner')

    def test_other_author_cannot_edit_or_update(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.edit_url).status_code, 403)
        self.assertEqual(self.client.post(self.update_url, self.payload).status_code, 403)
        self.assertNotContains(self.client.get(self.profile_url), 'Edit Profile')
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.display_name, 'Owner')

    def test_owner_can_edit_and_update_with_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        self.assertContains(client.get(self.profile_url), 'Edit Profile')
        self.assertEqual(client.get(self.edit_url).status_code, 200)
        self.assertEqual(client.post(self.update_url, self.payload).status_code, 403)
        response = client.post(
            self.update_url, self.payload,
            HTTP_X_CSRFTOKEN=client.cookies['csrftoken'].value,
        )
        self.assertRedirects(response, self.profile_url)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.display_name, 'Updated')
        self.assertEqual(self.owner.description, 'New description')

    def test_update_requires_post(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.update_url).status_code, 405)
