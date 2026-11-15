"""Persistent peer configuration, credential storage, and admin permissions."""
from cryptography.fernet import Fernet
from django.contrib.admin.models import LogEntry
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse

from social.forms import RemoteNodeAdminForm
from social.models import Author, RemoteNode, normalize_node_url


@override_settings(NODE_CREDENTIAL_KEY=Fernet.generate_key().decode(),
                   PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class RemoteNodeTests(TestCase):
    def node(self, url='https://peer.example/social/api/', **changes):
        node = RemoteNode(api_base_url=url, outbound_username='peer-user', **changes)
        node.set_outbound_password('remote-secret')
        node.save()
        return node

    def test_normalizes_root_api_prefix_host_and_port(self):
        examples = {
            'HTTPS://PEER.example:443': 'https://peer.example/api/',
            'http://localhost:8001/': 'http://localhost:8001/api/',
            'https://peer.example/social/': 'https://peer.example/social/api/',
            'https://peer.example/social/api///': 'https://peer.example/social/api/',
            'http://[::1]:8001/api': 'http://[::1]:8001/api/',
        }
        for value, expected in examples.items():
            with self.subTest(value=value):
                self.assertEqual(normalize_node_url(value), expected)

    def test_rejects_unsafe_or_ambiguous_urls(self):
        for value in ('ftp://peer.example/', 'https://user:secret@peer.example/',
                      'https://peer.example/?token=x', 'https://peer.example/#fragment',
                      'https://peer.example/a/../api', 'https://peer.example:bad/api'):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                normalize_node_url(value)

    def test_canonical_url_is_unique_for_orm_and_admin_form(self):
        self.node('https://peer.example/api/')
        with self.assertRaises(ValidationError):
            self.node('https://PEER.example:443/')
        form = RemoteNodeAdminForm(data={
            'api_base_url': 'https://PEER.example:443/', 'outbound_username': 'peer',
            'outbound_password': 'secret', 'outbound_enabled': True,
        })
        self.assertFalse(form.is_valid())
        self.assertIn('api_base_url', form.errors)

    def test_credentials_are_directional_and_not_stored_as_plaintext(self):
        node = RemoteNode(
            api_base_url='https://peer.example/', outbound_username='outgoing-user',
            inbound_username='incoming-user', inbound_enabled=True)
        node.set_outbound_password('outgoing-secret')
        node.set_inbound_password('incoming-secret')
        node.save()
        node.refresh_from_db()
        self.assertEqual(node.get_outbound_password(), 'outgoing-secret')
        self.assertTrue(node.check_inbound_password('incoming-secret'))
        self.assertFalse(node.check_inbound_password('outgoing-secret'))
        self.assertFalse(node.check_inbound_password('wrong'))
        self.assertNotIn('incoming-secret', node.inbound_password_hash)
        self.assertNotIn('outgoing-secret', node.outbound_password_encrypted)
        with connection.cursor() as cursor:
            cursor.execute('SELECT inbound_password_hash, outbound_password_encrypted FROM social_remotenode WHERE id = %s', [node.pk])
            self.assertEqual(cursor.fetchone(), (node.inbound_password_hash, node.outbound_password_encrypted))
        self.assertEqual(str(node), 'https://peer.example/api/')

    def test_multiple_nodes_can_omit_inbound_credentials(self):
        for hostname in ('one', 'two'):
            node = self.node('https://' + hostname + '.example/')
            self.assertIsNone(node.inbound_username)
            self.assertFalse(node.inbound_enabled)

    def test_inbound_usernames_are_unique(self):
        for hostname in ('one', 'two'):
            node = RemoteNode(api_base_url='https://' + hostname + '.example/',
                              outbound_username='out', outbound_enabled=False, inbound_username='shared')
            node.set_inbound_password('secret')
            if hostname == 'one':
                node.save()
            else:
                with self.assertRaises(ValidationError):
                    node.save()

    def test_enabled_directions_require_credentials(self):
        for changes in ({'outbound_enabled': True},
                        {'outbound_enabled': False, 'inbound_enabled': True},
                        {'outbound_enabled': False, 'inbound_username': 'incomplete'}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                RemoteNode(api_base_url='https://peer.example/', outbound_username='peer', **changes).save()

    def test_missing_invalid_or_wrong_key_fails_closed(self):
        node = self.node()
        for key in ('', 'invalid', Fernet.generate_key().decode()):
            with self.subTest(key_present=bool(key)), override_settings(NODE_CREDENTIAL_KEY=key):
                with self.assertRaises(ImproperlyConfigured):
                    node.get_outbound_password()
        with override_settings(NODE_CREDENTIAL_KEY=''):
            with self.assertRaises(ImproperlyConfigured):
                node.set_outbound_password('replacement')


@override_settings(NODE_CREDENTIAL_KEY=Fernet.generate_key().decode(),
                   PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class RemoteNodeAdminTests(TestCase):
    def setUp(self):
        self.admin = Author.objects.create_superuser(username='admin', password='password', display_name='Admin')
        self.member = Author.objects.create_user(username='member', password='password', display_name='Member', is_active=True)
        self.payload = {
            'api_base_url': 'https://PEER.example:443/social/',
            'outbound_username': 'remote-login', 'outbound_password': 'remote-secret',
            'outbound_enabled': 'on',
        }

    def add_node(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse('admin:social_remotenode_add'), self.payload)
        self.assertEqual(response.status_code, 302, getattr(response, 'context', None))
        return RemoteNode.objects.get()

    def test_add_with_only_url_username_password_then_rotate_and_disable(self):
        node = self.add_node()
        self.assertEqual(node.api_base_url, 'https://peer.example/social/api/')
        self.assertEqual(node.get_outbound_password(), 'remote-secret')
        url = reverse('admin:social_remotenode_change', args=[node.pk])
        payload = {**self.payload, 'outbound_password': '', 'inbound_username': 'peer-in',
                   'inbound_password': 'incoming-secret', 'inbound_enabled': 'on'}
        self.assertEqual(self.client.post(url, payload).status_code, 302)
        node.refresh_from_db()
        self.assertEqual(node.get_outbound_password(), 'remote-secret')
        self.assertTrue(node.check_inbound_password('incoming-secret'))
        self.assertTrue(node.inbound_enabled)
        old_created, old_updated = node.created_at, node.updated_at
        payload.update(outbound_password='replacement', inbound_password='', inbound_enabled='', outbound_enabled='')
        self.assertEqual(self.client.post(url, payload).status_code, 302)
        node.refresh_from_db()
        self.assertFalse(node.inbound_enabled)
        self.assertFalse(node.outbound_enabled)
        self.assertEqual(node.get_outbound_password(), 'replacement')
        self.assertTrue(node.check_inbound_password('incoming-secret'))
        self.assertEqual(node.created_at, old_created)
        self.assertGreater(node.updated_at, old_updated)
        self.assertEqual(self.client.post(reverse('admin:social_remotenode_delete', args=[node.pk]), {'post': 'yes'}).status_code, 302)
        self.assertFalse(RemoteNode.objects.exists())

    def test_admin_pages_and_log_do_not_expose_secrets(self):
        node = self.add_node()
        url = reverse('admin:social_remotenode_change', args=[node.pk])
        for response in (self.client.get(url), self.client.post(url, {**self.payload, 'api_base_url': 'bad'})):
            self.assertEqual(response.status_code, 200)
            for secret in ('remote-secret', node.outbound_password_encrypted):
                self.assertNotContains(response, secret)
            self.assertNotContains(response, 'name="outbound_password_encrypted"')
            self.assertNotContains(response, 'name="inbound_password_hash"')
        self.assertNotIn('remote-secret', str(list(LogEntry.objects.values())))

    def test_missing_key_is_a_form_error_without_saving_or_echoing_password(self):
        self.client.force_login(self.admin)
        with override_settings(NODE_CREDENTIAL_KEY=''):
            response = self.client.post(reverse('admin:social_remotenode_add'), self.payload)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'NODE_CREDENTIAL_KEY')
        self.assertNotContains(response, 'remote-secret')
        self.assertFalse(RemoteNode.objects.exists())

    def test_anonymous_member_and_unprivileged_staff_cannot_manage_nodes(self):
        node = self.add_node()
        staff = Author.objects.create_user(username='staff', display_name='Staff', is_active=True, is_staff=True)
        for user in (None, self.member, staff):
            self.client.logout()
            if user:
                self.client.force_login(user)
            for route, args in (('admin:social_remotenode_add', []),
                                ('admin:social_remotenode_change', [node.pk]),
                                ('admin:social_remotenode_delete', [node.pk])):
                with self.subTest(user=user, route=route):
                    response = self.client.post(reverse(route, args=args), {**self.payload, 'post': 'yes'})
                    self.assertEqual(response.status_code, 403 if user == staff else 302)
        self.assertEqual(RemoteNode.objects.count(), 1)
