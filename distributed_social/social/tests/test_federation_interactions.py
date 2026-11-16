"""Regression coverage for the previously missing cross-node paths."""
import base64
from io import StringIO
from unittest.mock import Mock, patch

from cryptography.fernet import Fernet
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from social import entry_federation as federation
from social.models import Author, Comment, Entry, Following, Like, PendingFollowRemoval, RemoteNode
from social.visibility import can_view_entry, visible_to

PEER = 'https://peer.example/api/'
REMOTE = PEER + 'authors/bob'


@override_settings(NODE_CREDENTIAL_KEY=Fernet.generate_key().decode(),
                   PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class FederationInteractionTests(TestCase):
    def setUp(self):
        self.alice = Author.objects.create_user('alice', 'pw', display_name='Alice', is_active=True)
        self.carol = Author.objects.create_user('carol', 'pw', display_name='Carol', is_active=True)
        self.entry = Entry.objects.create(author=self.alice.id, title='Local',
            content='hello', contentType='text/plain', visibility='PUBLIC')
        node = RemoteNode(api_base_url=PEER, outbound_username='out',
            inbound_username='in', inbound_enabled=True)
        node.set_outbound_password('secret')
        node.set_inbound_password('secret')
        node.save()
        self.node = APIClient()
        credentials = base64.b64encode(b'in:secret').decode()
        self.node.credentials(HTTP_AUTHORIZATION='Basic ' + credentials)
        self.inbox = reverse('inbox', args=[self.alice.serial])
        self.client.force_login(self.alice)

    def comment(self, target=None):
        return {'type': 'comment', 'id': REMOTE + '/commented/c1',
            'author': {'id': REMOTE, 'displayName': 'Bob'},
            'entry': target or self.entry.id, 'comment': 'From Bob', 'contentType': 'text/plain'}

    def remote_entry(self, **changes):
        return {'type': 'entry', 'id': REMOTE + '/entries/e1', 'author': {'id': REMOTE},
            'title': 'Remote', 'content': 'hello', 'contentType': 'text/plain',
            'visibility': 'PUBLIC', **changes}

    @patch('social.entry_federation.requests.post', return_value=Mock(status_code=200))
    def test_inbox_interactions_are_idempotent_and_redistributed(self, post):
        Following.objects.create(follower=REMOTE, following=self.alice.id, accepted=True)
        for _ in range(2):
            self.assertEqual(self.node.post(self.inbox, self.comment(), format='json').status_code, 200)
        comment = Comment.objects.get()
        like = {'type': 'like', 'id': REMOTE + '/liked/l1',
                'author': {'id': REMOTE}, 'object': comment.id}
        for _ in range(2):
            self.assertEqual(self.node.post(self.inbox, like, format='json').status_code, 200)
        self.assertEqual(Like.objects.count(), 1)
        preview = post.call_args.kwargs['json']['comments']['src'][0]
        self.assertEqual(preview['id'], comment.id)
        self.assertEqual(preview['likes']['count'], 1)

    @patch('social.entry_federation.requests.post', return_value=Mock(status_code=200))
    def test_remote_browser_actions_deliver_full_ids_and_replay(self, post):
        entry = federation.store_remote_entry(self.remote_entry(), PEER, self.alice.id)
        comment_url = reverse('create_comment_fqid', kwargs={'entry_fqid': entry.id})
        self.assertEqual(self.client.post(comment_url, {'comment': 'From Alice'}).status_code, 302)
        self.assertEqual(post.call_args.args[0], REMOTE + '/inbox')
        self.assertEqual(post.call_args.kwargs['json']['entry'], entry.id)
        self.assertEqual(self.client.post(reverse('like_entry_fqid', kwargs={'entry_fqid': entry.id})).status_code, 302)
        self.assertEqual(post.call_args.kwargs['json']['object'], entry.id)
        comment = Comment.objects.get()
        like_url = reverse('like_comment_fqid', kwargs={'entry_fqid': entry.id, 'comment_id': comment.id})
        self.assertEqual(self.client.post(like_url).status_code, 302)
        self.assertEqual(post.call_args.kwargs['json']['object'], comment.id)
        self.assertContains(self.client.get(reverse('comment_section_fqid', kwargs={'entry_fqid': entry.id})), 'From Alice')
        post.reset_mock()
        call_command('sync_federation', stdout=StringIO())
        self.assertEqual(post.call_count, 3)

    def test_origin_previews_import_and_cannot_forge_local_activity(self):
        data = self.remote_entry()
        data['comments'] = {'src': [self.comment(data['id'])]}
        self.assertEqual(self.node.post(self.inbox, data, format='json').status_code, 200)
        self.assertEqual(Comment.objects.get().comment, 'From Bob')
        data['comments']['src'][0]['id'] = self.alice.id + '/commented/forged'
        data['comments']['src'][0]['author'] = {'id': self.alice.id}
        data['content'] = 'must roll back'
        self.assertEqual(self.node.post(self.inbox, data, format='json').status_code, 400)
        self.assertEqual(Entry.objects.get(id=data['id']).content, 'hello')

    def test_revocation_is_per_inbox_and_allows_regrant(self):
        for author in (self.alice, self.carol):
            Following.objects.create(follower=author.id, following=REMOTE, accepted=True)
            Following.objects.create(follower=REMOTE, following=author.id, accepted=True)
            federation.store_remote_entry(self.remote_entry(visibility='FRIENDS'), PEER, author.id)
        revoked = self.remote_entry(visibility='DELETED', revoked=True)
        federation.store_remote_entry(revoked, PEER, self.alice.id)
        entry = Entry.objects.get(id=revoked['id'])
        self.assertFalse(can_view_entry(self.alice, entry, False))
        self.assertTrue(can_view_entry(self.carol, entry, False))
        self.assertFalse(visible_to(Entry.objects.filter(id=entry.id), self.alice, False).exists())
        federation.store_remote_entry(revoked, PEER, self.carol.id)
        self.assertFalse(can_view_entry(None, entry, False))
        federation.store_remote_entry(self.remote_entry(), PEER, self.alice.id)
        entry.refresh_from_db()
        self.assertTrue(can_view_entry(self.alice, entry, False))

    def test_unknown_delete_is_a_tombstone(self):
        data = self.remote_entry(visibility='DELETED')
        federation.store_remote_entry(data, PEER, self.alice.id)
        federation.store_remote_entry(self.remote_entry(), PEER, self.alice.id)
        self.assertEqual(Entry.objects.get(id=data['id']).visibility, 'DELETED')

    def test_inbox_rejects_spoofed_and_malformed_interactions(self):
        data = self.comment()
        data['author'] = {'id': self.alice.id}
        self.assertEqual(self.node.post(self.inbox, data, format='json').status_code, 400)
        data = self.comment()
        data['published'] = '2026-99-99T00:00:00Z'
        self.assertEqual(self.node.post(self.inbox, data, format='json').status_code, 400)
        url = reverse('create_comment', kwargs={'entry_id': self.entry.id})
        self.assertEqual(self.node.post(url, {'comment': 'no identity', 'contentType': 'text/plain'}, format='json').status_code, 403)
        self.assertFalse(Comment.objects.exists())

    @patch('social.entry_federation.requests.get')
    def test_fetch_accepts_canonical_slash_and_empty_optional_profile_fields(self, get):
        response = Mock(status_code=200)
        response.json.return_value = {'id': REMOTE, 'displayName': 'Bob', 'profileImage': '', 'github': ''}
        get.side_effect = [Mock(status_code=301), response]
        self.assertEqual(federation.fetch_remote_author(REMOTE)['id'], REMOTE)
        self.assertEqual(get.call_args.args[0], REMOTE + '/')
        self.assertFalse(get.call_args.kwargs['allow_redirects'])

    @patch('social.entry_federation.requests.get')
    def test_fetched_profile_must_match_requested_remote_author(self, get):
        get.return_value = Mock(status_code=200)
        get.return_value.json.return_value = {'id': self.alice.id, 'displayName': 'Forged'}
        self.assertIsNone(federation.fetch_remote_author(REMOTE))
        self.alice.refresh_from_db()
        self.assertEqual(self.alice.display_name, 'Alice')

    @patch('social.entry_federation.requests.delete', return_value=Mock(status_code=204))
    def test_relationship_removal_is_directional_and_peer_scoped(self, delete):
        Following.objects.create(follower=self.alice.id, following=REMOTE, accepted=True)
        url = reverse('following_detail', kwargs={'serial': self.alice.serial, 'foreign_fqid': REMOTE})
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertIn('/followers/', delete.call_args.args[0])
        Following.objects.create(follower=REMOTE, following=self.alice.id, accepted=True)
        url = reverse('followers_detail', kwargs={'serial': self.alice.serial, 'foreign_fqid': REMOTE})
        self.assertEqual(self.node.delete(url).status_code, 204)
        self.assertFalse(Following.objects.exists())
        other = reverse('followers_detail', kwargs={'serial': self.alice.serial, 'foreign_fqid': 'https://other.example/api/authors/x'})
        self.assertEqual(self.node.delete(other).status_code, 403)

    @patch('social.entry_federation.requests.delete', return_value=Mock(status_code=503))
    def test_offline_peer_does_not_prevent_removal_and_notification_is_retried(self, delete):
        Following.objects.create(follower=self.alice.id, following=REMOTE, accepted=True)
        url = reverse('following_detail', kwargs={'serial': self.alice.serial, 'foreign_fqid': REMOTE})
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertFalse(Following.objects.exists())
        self.assertEqual(PendingFollowRemoval.objects.count(), 1)
        delete.return_value.status_code = 204
        call_command('sync_federation', stdout=StringIO())
        self.assertFalse(PendingFollowRemoval.objects.exists())
