"""Acceptance tests for node administration and architecture user stories.

These exercise the required behavior through HTTP requests and the migrated
database schema. Product failures should remain visible in CI.
"""
import base64
from html.parser import HTMLParser
from urllib.parse import urlsplit

from django.apps import apps
from django.db import connection, models, transaction
from django.test import Client, TestCase
from django.urls import reverse

from social.models import Author, Comment, Entry, Following, Like


class NodeAdministrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = Author.objects.create_superuser(
            username='admin', password='Admin-test-password-439!', display_name='Admin',
        )
        cls.author = Author.objects.create_user(
            username='member', password='Member-test-password-439!', display_name='Member',
            is_active=True,
        )

    def admin_edit_payload(self, author, **changes):
        return {
            'username': author.username, 'display_name': author.display_name,
            'description': author.description, 'profile_image': author.profile_image,
            'github': author.github, 'is_active': 'on' if author.is_active else '',
            'date_joined_0': author.date_joined.strftime('%Y-%m-%d'),
            'date_joined_1': author.date_joined.strftime('%H:%M:%S'),
            **changes,
        }

    def test_admin_can_add_modify_and_delete_author_through_admin_ui(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse('admin:social_author_add'), {
            'username': 'newmember', 'display_name': 'New Member',
            'password1': 'New-member-password-439!', 'password2': 'New-member-password-439!',
            'usable_password': 'true',
        })
        self.assertEqual(response.status_code, 302, getattr(response, 'context', None))
        added = Author.objects.get(username='newmember')
        self.assertTrue(added.check_password('New-member-password-439!'))
        change_url = reverse('admin:social_author_change', args=[added.pk])
        response = self.client.post(change_url, self.admin_edit_payload(
            added, display_name='Corrected Name', description='Corrected bio', is_active='on',
        ))
        self.assertEqual(response.status_code, 302)
        added.refresh_from_db()
        self.assertEqual(added.display_name, 'Corrected Name')
        self.assertEqual(added.description, 'Corrected bio')
        self.assertTrue(added.is_active)
        response = self.client.post(reverse('admin:social_author_delete', args=[added.pk]), {'post': 'yes'})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Author.objects.filter(pk=added.pk).exists())
        self.assertTrue(Author.objects.filter(pk=self.author.pk).exists())

    def test_non_admin_cannot_manage_authors(self):
        for user in (None, self.author):
            if user:
                self.client.force_login(user)
            else:
                self.client.logout()
            for route, args in (('admin:social_author_add', []),
                                ('admin:social_author_change', [self.admin.pk]),
                                ('admin:social_author_delete', [self.admin.pk])):
                with self.subTest(user=user, route=route):
                    response = self.client.post(reverse(route, args=args), {'post': 'yes'})
                    self.assertEqual(response.status_code, 302)
                    self.assertIn(reverse('admin:login'), response.url)
        self.assertEqual(Author.objects.count(), 2)

    def test_signup_to_admin_approval_and_revocation(self):
        password = 'Applicant-test-password-439!'
        response = self.client.post(reverse('signup'), {
            'username': 'applicant', 'display_name': 'Applicant',
            'password1': password, 'password2': password,
        })
        self.assertEqual(response.status_code, 302)
        applicant = Author.objects.get(username='applicant')
        applicant_client = Client()
        self.assertFalse(applicant_client.login(username='applicant', password=password))
        self.client.force_login(self.admin)
        response = self.client.post(reverse('admin:social_author_change', args=[applicant.pk]),
                                    self.admin_edit_payload(applicant, is_active='on'))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(applicant_client.login(username='applicant', password=password))
        protected_url = reverse('editprofile', args=[applicant.serial])
        self.assertEqual(applicant_client.get(protected_url).status_code, 200)
        applicant.refresh_from_db()
        response = self.client.post(reverse('admin:social_author_change', args=[applicant.pk]),
                                    self.admin_edit_payload(applicant, is_active=''))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(applicant_client.get(protected_url).status_code, 302)
        self.assertFalse(applicant_client.login(username='applicant', password=password))

    def test_approval_queue_is_restricted_to_admins(self):
        Author.objects.create_user(username='pending-private', display_name='Pending Private')
        url = reverse('admin_verify_users')
        for user in (None, self.author):
            if user:
                self.client.force_login(user)
            else:
                self.client.logout()
            with self.subTest(user=user):
                response = self.client.get(url)
                self.assertIn(response.status_code, (302, 403))
                self.assertNotContains(response, 'pending-private', status_code=response.status_code)

    def test_approval_queue_requires_author_change_permission(self):
        staff = Author.objects.create_user(username='staff', display_name='Staff',
                                           is_active=True, is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse('admin_verify_users')).status_code, 403)
        pending = Author.objects.create_user(username='pending', display_name='Pending')
        self.client.force_login(self.admin)
        response = self.client.get(reverse('admin_verify_users'))
        self.assertContains(response, '<button type="submit">Activate</button>', html=True)
        self.assertContains(response, pending.pk)

    def test_quick_activate_button_activates_only_selected_user_with_csrf(self):
        pending = Author.objects.create_user(username='pending', display_name='Pending')
        other = Author.objects.create_user(username='other-pending', display_name='Other Pending')
        url = reverse('admin_verify_users')
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        self.assertEqual(client.get(url, {'author_id': pending.pk}).status_code, 200)
        pending.refresh_from_db()
        self.assertFalse(pending.is_active)
        self.assertEqual(client.post(url, {'author_id': pending.pk}).status_code, 403)
        pending.refresh_from_db()
        self.assertFalse(pending.is_active)
        response = client.post(url, {'author_id': pending.pk},
                               HTTP_X_CSRFTOKEN=client.cookies['csrftoken'].value)
        self.assertRedirects(response, url)
        pending.refresh_from_db()
        other.refresh_from_db()
        self.assertTrue(pending.is_active)
        self.assertFalse(pending.is_staff)
        self.assertFalse(pending.is_superuser)
        self.assertFalse(other.is_active)
        response = client.get(url)
        self.assertNotContains(response, pending.pk)
        self.assertContains(response, other.pk)

    def test_quick_activation_requires_admin_permission_and_valid_target(self):
        pending = Author.objects.create_user(username='pending', display_name='Pending')
        staff = Author.objects.create_user(username='staff', display_name='Staff',
                                           is_active=True, is_staff=True)
        url = reverse('admin_verify_users')
        for user, expected_status in ((None, 302), (self.author, 302), (staff, 403)):
            if user:
                self.client.force_login(user)
            else:
                self.client.logout()
            with self.subTest(user=user):
                self.assertEqual(self.client.post(url, {'author_id': pending.pk}).status_code, expected_status)
                pending.refresh_from_db()
                self.assertFalse(pending.is_active)
        self.client.force_login(self.admin)
        for payload in ({}, {'author_id': 'https://missing.example/author'}):
            self.assertEqual(self.client.post(url, payload).status_code, 404)

    def test_multiple_authors_have_distinct_profiles_credentials_and_entries(self):
        other = Author.objects.create_user(username='other', password='Other-test-password-439!',
                                           display_name='Other', is_active=True)
        directory = self.client.get(reverse('index'))
        for author in (self.author, other):
            self.assertContains(directory, reverse('authorprofile', args=[author.serial]))
        self.assertNotEqual(other.id, self.author.id)
        clients = [Client(), Client()]
        for author, client in zip((self.author, other), clients):
            client.force_login(author)
            response = client.post(reverse('entry_list', args=[author.serial]), {
                'title': author.username + ' post', 'content': author.username,
                'contentType': 'text/plain', 'visibility': 'PUBLIC',
            }, content_type='application/json')
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.json()['author']['id'], author.id)
        self.assertEqual({e.author for e in Entry.objects.all()}, {self.author.id, other.id})
        self.assertEqual(clients[0].session['_auth_user_id'], self.author.id)
        self.assertEqual(clients[1].session['_auth_user_id'], other.id)


class AlternateClientTests(TestCase):
    def test_json_entry_lifecycle_with_http_authentication_and_no_browser_session(self):
        author = Author.objects.create_user(username='apiuser', password='API-test-password-439!',
                                           display_name='API User', is_active=True)
        credentials = base64.b64encode(b'apiuser:API-test-password-439!').decode()
        client = Client(HTTP_AUTHORIZATION='Basic ' + credentials, HTTP_ACCEPT='application/json')
        list_url = reverse('entry_list', args=[author.serial])
        payload = {'title': 'Alternate client', 'content': 'Public content',
                   'contentType': 'text/plain', 'visibility': 'PUBLIC'}
        response = client.post(list_url, payload, content_type='application/json')
        self.assertEqual(response.status_code, 201)
        self.assertTrue(response['Content-Type'].startswith('application/json'))
        entry_id = response.json()['id']
        detail_url = reverse('entry_detail', args=[author.serial, entry_id.rsplit('/', 1)[1]])
        self.assertEqual(client.get(detail_url).json()['id'], entry_id)
        self.assertIn(entry_id, {e['id'] for e in client.get(list_url).json()['entries']})
        response = client.put(detail_url, {**payload, 'title': 'Updated by API'}, content_type='application/json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(client.get(detail_url).json()['title'], 'Updated by API')
        self.assertEqual(client.delete(detail_url).status_code, 204)
        self.assertEqual(client.get(detail_url).status_code, 404)
        self.assertNotIn('_auth_user_id', client.session)


class RelationalStorageTests(TestCase):
    def test_records_are_queryable_and_transactions_roll_back(self):
        author = Author.objects.create_user(username='sqluser', display_name='SQL User')
        entry = Entry.objects.create(author=author.pk, title='SQL entry', content='content', contentType='text/plain')
        # Exercise the actual relational database, independent of ORM reads.
        quote = connection.ops.quote_name
        with connection.cursor() as cursor:
            cursor.execute(f'SELECT title FROM {quote(Entry._meta.db_table)} WHERE author = %s', [author.pk])
            self.assertEqual(cursor.fetchall(), [('SQL entry',)])
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                Entry.objects.filter(pk=entry.pk).update(title='Uncommitted')
                raise RuntimeError('rollback')
        entry.refresh_from_db()
        self.assertEqual(entry.title, 'SQL entry')

    def test_collections_use_relational_rows_instead_of_array_fields(self):
        # This guards schema-level collection storage. Arbitrary user text is not
        # prohibited from containing JSON-looking text or Markdown lists.
        for model in apps.get_app_config('social').get_models():
            for field in model._meta.local_fields:
                with self.subTest(model=model.__name__, field=field.name):
                    self.assertNotIsInstance(field, models.JSONField)
                    self.assertNotEqual(field.get_internal_type(), 'ArrayField')
                    self.assertFalse(hasattr(field, 'base_field'), 'Collection-valued database field')
        a = Author.objects.create_user(username='a', display_name='A')
        b = Author.objects.create_user(username='b', display_name='B')
        c = Author.objects.create_user(username='c', display_name='C')
        Following.objects.create(follower=a.id, following=b.id)
        Following.objects.create(follower=a.id, following=c.id)
        self.assertEqual(Following.objects.filter(follower=a.id).count(), 2)
        self.assertTrue(Author._meta.get_field('groups').remote_field.through._meta.managed)

    def test_common_lookup_columns_have_database_indexes(self):
        # Check the migrated database rather than only model declarations.
        # An index helps a lookup when its leading column matches that lookup.
        lookups = ((Author, 'username'), (Entry, 'author'), (Entry, 'visibility'),
                   (Following, 'follower'), (Following, 'following'),
                   (Comment, 'entry'), (Like, 'object'))
        with connection.cursor() as cursor:
            for model, column in lookups:
                with self.subTest(model=model.__name__, column=column):
                    constraints = connection.introspection.get_constraints(cursor, model._meta.db_table)
                    self.assertTrue(any(
                        (item['index'] or item['unique'] or item['primary_key'])
                        and item['columns'] and item['columns'][0] == column
                        for item in constraints.values()
                    ), f'Missing index for {model.__name__}.{column}')


class BrowserResources(HTMLParser):
    """Collect application resources and form actions; remote image loads are allowed."""
    def __init__(self):
        super().__init__()
        self.urls = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        keys = [] if tag == 'img' else ['src', 'poster']
        if tag == 'form':
            keys.append('action')
        if tag == 'link' and any(rel in attrs.get('rel', '').split() for rel in ('stylesheet', 'preload', 'prefetch', 'modulepreload')):
            keys.append('href')
        for key in keys:
            if attrs.get(key):
                self.urls.append(attrs[key])
        if tag != 'img' and 'srcset' in attrs:
            self.urls.extend(item.strip().split()[0] for item in attrs['srcset'].split(',') if item.strip())


class NodeUITests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.author = Author.objects.create_user(username='uiuser', display_name='UI User', is_active=True)

    def assert_local_app_requests(self, response):
        self.assertEqual(response.status_code, 200)
        parser = BrowserResources()
        parser.feed(response.content.decode())
        external = [url for url in parser.urls if urlsplit(url).netloc not in ('', 'testserver')
                    or urlsplit(url).scheme not in ('', 'http', 'https', 'data')]
        self.assertEqual(external, [], f'Application requests would contact another server: {external}')

    def test_html_and_json_routes_are_served_by_the_same_django_app(self):
        entry = Entry.objects.create(author=self.author.id, title='One server', content='content', contentType='text/plain')
        pages = [reverse('index'), reverse('signup'), reverse('login'), reverse('stream_page'),
                 reverse('browse_page'), reverse('authorprofile', args=[self.author.serial]),
                 reverse('entry_detail_page', args=[self.author.serial, entry.id.rsplit('/', 1)[1]])]
        for url in pages:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertTrue(response['Content-Type'].startswith('text/html'))
                self.assert_local_app_requests(response)
        for route in ('stream_api', 'entry_browse_page'):
            response = self.client.get(reverse(route), HTTP_ACCEPT='application/json')
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response['Content-Type'].startswith('application/json'))

    def test_remote_profile_images_render_with_local_app_requests(self):
        self.author.profile_image = 'https://external.example/avatar.png'
        self.author.save()
        response = self.client.get(reverse('authorprofile', args=[self.author.serial]))
        self.assertContains(response, 'src="https://external.example/avatar.png"')
        self.assert_local_app_requests(response)

    def test_remote_markdown_images_render_with_local_app_requests(self):
        entry = Entry.objects.create(author=self.author.id, title='External image',
                                     content='![remote](https://external.example/tracking.png)', contentType='text/markdown')
        response = self.client.get(reverse('entry_detail_page', args=[
            self.author.serial, entry.id.rsplit('/', 1)[1]]))
        self.assertContains(response, 'src="https://external.example/tracking.png"')
        self.assert_local_app_requests(response)

    def test_profile_text_and_plain_entries_escape_html(self):
        malicious = '<script>alert(1)</script><img src=x onerror=alert(1)>'
        self.author.display_name = malicious
        self.author.description = malicious
        self.author.save()
        entry = Entry.objects.create(author=self.author.id, title=malicious, content=malicious, contentType='text/plain')
        for url in (reverse('authorprofile', args=[self.author.serial]), reverse('entry_detail_page', args=[
                self.author.serial, entry.id.rsplit('/', 1)[1]])):
            response = self.client.get(url)
            self.assertNotContains(response, '<script>')
            self.assertNotContains(response, '<img src=x onerror=')
            self.assertContains(response, '&lt;script&gt;')
