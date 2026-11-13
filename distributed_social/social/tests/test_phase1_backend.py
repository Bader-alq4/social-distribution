"""Regression coverage for the Phase 1 backend audit."""
import base64

from django.db import connection, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from social.models import (
    Author, Comment, Entry, EntryRecipient, Following, GitHubImportedEvent,
    GitHubSyncState, Like,
)


class Phase1IndexTests(TestCase):
    def test_migrated_indexes_cover_author_and_collection_queries(self):
        expected = (
            (Comment, ['author', 'published']),
            (Comment, ['entry', 'published', 'id']),
            (Like, ['author', 'published']),
            (Like, ['object', 'published', 'id']),
            (Following, ['follower', 'accepted']),
        )
        with connection.cursor() as cursor:
            for model, columns in expected:
                with self.subTest(model=model.__name__, columns=columns):
                    constraints = connection.introspection.get_constraints(cursor, model._meta.db_table)
                    self.assertTrue(any(
                        item['index'] and item['columns'] == columns
                        for item in constraints.values()
                    ))


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class AuthorCleanupTests(TestCase):
    def setUp(self):
        self.removed = Author.objects.create_user(username='removed', display_name='Removed')
        self.kept = Author.objects.create_user(username='kept', display_name='Kept')
        self.entry = Entry.objects.create(author=self.removed.pk, title='Remove', content='x', contentType='text/plain')
        self.kept_entry = Entry.objects.create(author=self.kept.pk, title='Keep', content='x', contentType='text/plain')
        self.comments = [
            Comment.objects.create(author=self.kept.pk, entry=self.entry.pk, comment='Remove', contentType='text/plain'),
            Comment.objects.create(author=self.removed.pk, entry=self.kept_entry.pk, comment='Remove', contentType='text/plain'),
        ]
        self.kept_comment = Comment.objects.create(author=self.kept.pk, entry=self.kept_entry.pk, comment='Keep', contentType='text/plain')
        for target in [self.entry.pk, *(c.pk for c in self.comments)]:
            Like.objects.create(author=self.kept.pk, object=target)
            Like.objects.create(author=self.kept.pk, object=target.replace('/api/', '/', 1))
        Like.objects.create(author=self.removed.pk, object=self.kept_entry.pk)
        self.kept_like = Like.objects.create(author=self.kept.pk, object=self.kept_comment.pk)
        Following.objects.create(follower=self.removed.pk, following=self.kept.pk)
        Following.objects.create(follower=self.kept.pk, following=self.removed.pk, accepted=True)
        EntryRecipient.objects.create(entry=self.entry, inbox_url='https://peer.example/inbox')
        GitHubSyncState.objects.create(author=self.removed, github_username='removed')
        GitHubImportedEvent.objects.create(author=self.removed, event_id='1', entry=self.entry)

    def assert_cleanup(self):
        self.assertEqual(list(Entry.objects.values_list('pk', flat=True)), [self.kept_entry.pk])
        self.assertEqual(list(Comment.objects.values_list('pk', flat=True)), [self.kept_comment.pk])
        self.assertEqual(list(Like.objects.values_list('pk', flat=True)), [self.kept_like.pk])
        for model in (Following, EntryRecipient, GitHubSyncState, GitHubImportedEvent):
            self.assertFalse(model.objects.exists())
        self.assertTrue(Author.objects.filter(pk=self.kept.pk).exists())

    def test_instance_delete_cleans_url_relations(self):
        self.removed.delete()
        self.assert_cleanup()

    def test_bulk_delete_cleans_url_relations(self):
        Author.objects.filter(pk=self.removed.pk).delete()
        self.assert_cleanup()

    def test_cleanup_rolls_back_with_author_deletion(self):
        counts = {model: model.objects.count() for model in (Author, Entry, Comment, Like, Following, EntryRecipient, GitHubSyncState, GitHubImportedEvent)}
        with self.assertRaises(RuntimeError), transaction.atomic():
            Author.objects.filter(pk=self.removed.pk).delete()
            raise RuntimeError('abort')
        for model, count in counts.items():
            self.assertEqual(model.objects.count(), count)


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class Phase1PermissionTests(TestCase):
    def setUp(self):
        self.owner = Author.objects.create_user(username='owner', display_name='Owner', password='password', is_active=True)
        self.other = Author.objects.create_user(username='other', display_name='Other', password='password', is_active=True)
        self.entry = Entry.objects.create(author=self.owner.pk, title='Private', content='x', contentType='text/plain', visibility='FRIENDS')
        self.comment = Comment.objects.create(author=self.owner.pk, entry=self.entry.pk, comment='Private', contentType='text/plain')

    def test_anonymous_cannot_use_html_comment_handler(self):
        url = reverse('create_comment_page', args=[self.owner.serial, self.entry.pk.rsplit('/', 1)[1]])
        self.assertEqual(self.client.post(url, {'comment': 'x'}).status_code, 302)
        self.assertEqual(Comment.objects.count(), 1)

    def test_interactions_require_access_to_parent_entry(self):
        comment_url = reverse('create_comment', args=[self.entry.pk])
        like_url = reverse('like_comment', args=[self.comment.pk])
        self.client.force_login(self.other)
        for visibility in ('FRIENDS', 'DELETED'):
            self.entry.visibility = visibility
            self.entry.save()
            with self.subTest(visibility=visibility):
                response = self.client.post(comment_url, {'comment': 'x', 'contentType': 'text/plain'})
                self.assertEqual(response.status_code, 404)
                self.assertEqual(self.client.post(like_url).status_code, 400)
        self.assertEqual(Comment.objects.count(), 1)
        self.assertFalse(Like.objects.exists())

    def test_missing_parent_entry_cannot_receive_comments(self):
        self.client.force_login(self.owner)
        url = reverse('create_comment', args=[self.entry.pk + '-missing'])
        self.assertEqual(self.client.post(url, {'comment': 'x', 'contentType': 'text/plain'}).status_code, 404)
        self.assertEqual(Comment.objects.count(), 1)

    def test_revoked_session_and_basic_auth_cannot_write(self):
        session_client = Client()
        session_client.force_login(self.owner)
        auth = base64.b64encode(b'owner:password').decode()
        basic_client = Client(HTTP_AUTHORIZATION='Basic ' + auth)
        self.owner.is_active = False
        self.owner.save(update_fields=['is_active'])
        for client in (session_client, basic_client):
            with self.subTest(client=client):
                response = client.post(reverse('entry_list', args=[self.owner.serial]),
                    {'title': 'Forbidden', 'content': 'x', 'contentType': 'text/plain'}, content_type='application/json')
                self.assertIn(response.status_code, (401, 403))
                response = client.put(reverse('api_authorprofile', args=[self.owner.serial]),
                    {'displayName': 'Forbidden', 'is_active': True}, content_type='application/json')
                self.assertIn(response.status_code, (401, 403))
        self.owner.refresh_from_db()
        self.assertFalse(self.owner.is_active)
        self.assertEqual(self.owner.display_name, 'Owner')
        self.assertEqual(Entry.objects.count(), 1)

    def test_profile_update_cannot_grant_privileges_or_change_identity(self):
        self.client.force_login(self.owner)
        original_id = self.owner.pk
        response = self.client.put(reverse('api_authorprofile', args=[self.owner.serial]), {
            'id': self.other.pk, 'displayName': 'Updated', 'is_staff': True,
            'is_superuser': True, 'is_active': False, 'password': 'replacement',
        }, content_type='application/json')
        self.assertEqual(response.status_code, 200)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.pk, original_id)
        self.assertEqual(self.owner.display_name, 'Updated')
        self.assertFalse(self.owner.is_staff)
        self.assertFalse(self.owner.is_superuser)
        self.assertTrue(self.owner.is_active)
        self.assertTrue(self.owner.check_password('password'))
