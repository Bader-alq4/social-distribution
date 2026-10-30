from django.test import Client, TestCase
from django.urls import reverse

from social.models import Author


class SignUpTests(TestCase):
    def setUp(self):
        self.payload = {
            'username': 'newauthor',
            'display_name': 'New Author',
            'password1': 'A-strong-test-password-493!',
            'password2': 'A-strong-test-password-493!',
        }

    def test_signup_page_and_navigation(self):
        self.assertContains(self.client.get(reverse('signup')), 'csrfmiddlewaretoken')
        for page in ('index', 'login'):
            self.assertContains(self.client.get(reverse(page)), reverse('signup'))

    def test_signup_hashes_password_and_requires_approval(self):
        response = self.client.post(reverse('signup'), {
            **self.payload, 'is_active': 'true', 'is_staff': 'true',
            'is_superuser': 'true',
        }, follow=True)
        self.assertRedirects(response, reverse('login'))
        self.assertContains(response, 'An administrator must approve')
        author = Author.objects.get(username=self.payload['username'])
        self.assertEqual(author.display_name, self.payload['display_name'])
        self.assertTrue(author.check_password(self.payload['password1']))
        self.assertFalse(author.is_active)
        self.assertFalse(author.is_staff)
        self.assertFalse(author.is_superuser)
        self.assertNotIn('_auth_user_id', self.client.session)
        credentials = {'username': author.username, 'password': self.payload['password1']}
        self.assertFalse(self.client.login(**credentials))
        author.is_active = True
        author.save()
        self.assertTrue(self.client.login(**credentials))

    def test_invalid_signup_does_not_create_account(self):
        for overrides, field in (
            ({'password2': 'different'}, 'password2'),
            ({'password1': '123', 'password2': '123'}, 'password2'),
            ({'username': 'invalid name'}, 'username'),
            ({'display_name': ''}, 'display_name'),
        ):
            with self.subTest(field=field, overrides=overrides):
                response = self.client.post(reverse('signup'), {**self.payload, **overrides})
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context['form'].errors)
                self.assertFalse(Author.objects.exists())

    def test_duplicate_username_is_rejected(self):
        Author.objects.create_user(username=self.payload['username'], display_name='Existing')
        response = self.client.post(reverse('signup'), self.payload)
        self.assertIn('username', response.context['form'].errors)
        self.assertEqual(Author.objects.count(), 1)

    def test_signup_requires_csrf(self):
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(client.post(reverse('signup'), self.payload).status_code, 403)
        client.get(reverse('signup'))
        response = client.post(
            reverse('signup'), self.payload,
            HTTP_X_CSRFTOKEN=client.cookies['csrftoken'].value,
        )
        self.assertRedirects(response, reverse('login'))
