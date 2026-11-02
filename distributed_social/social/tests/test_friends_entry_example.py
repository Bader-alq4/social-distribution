"""Compare the supplied friends-only example with the real entry-detail API."""
from datetime import datetime
from unittest.mock import patch

from django.test import TestCase
from django.utils.dateparse import parse_datetime

from social.models import Author, Entry, Following
from social.serializers import EntrySerializer


class FriendsEntryExampleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.author = Author.objects.create_user(
            id='http://nodebbbb/api/authors/222', username='lara', display_name='Lara Croft',
            github='http://github.com/laracroft', profile_image='https://i.imgur.com/k7XVwpB.jpeg',
            is_active=True,
        )
        cls.friend = Author.objects.create_user(username='arjun', display_name='Arjun', is_active=True)
        cls.stranger = Author.objects.create_user(username='stranger', display_name='Stranger', is_active=True)
        cls.entry = Entry.objects.create(
            id=cls.author.id + '/entries/293', author=cls.author.id,
            title='DID YOU READ MY ENTRY YET?', description='Whatever',
            contentType='text/plain', content='Are you even reading my entries Arjun?',
            published=datetime.fromisoformat('2015-03-09T13:07:04+00:00'), visibility='FRIENDS',
        )
        Following.objects.create(follower=cls.friend.id, following=cls.author.id, accepted=True)
        Following.objects.create(follower=cls.author.id, following=cls.friend.id, accepted=True)
        cls.path = '/api/authors/222/entries/293'

    @patch('social.utils.HOST_PREFIX', 'http://nodebbbb/')
    def test_authorized_friend_receives_example_shape_and_values(self):
        self.client.force_login(self.friend)
        response = self.client.get(self.path)
        self.assertEqual(response.status_code, 200)
        actual = response.json()
        expected = {
            'type': 'entry', 'title': 'DID YOU READ MY ENTRY YET?',
            'id': 'http://nodebbbb/api/authors/222/entries/293',
            'web': 'http://nodebbbb/authors/222/entries/293',
            'description': 'Whatever', 'contentType': 'text/plain',
            'content': 'Are you even reading my entries Arjun?',
            'author': {
                'type': 'author', 'id': 'http://nodebbbb/api/authors/222',
                'host': 'http://nodebbbb/api/', 'displayName': 'Lara Croft',
                'web': 'http://nodebbbb/authors/222', 'github': 'http://github.com/laracroft',
                'profileImage': 'https://i.imgur.com/k7XVwpB.jpeg',
            },
            'comments': {
                'type': 'comments', 'id': 'http://nodebbbb/api/authors/222/entries/293/comments',
                # This node uses the entry page for collection HTML links.
                'web': 'http://nodebbbb/authors/222/entries/293',
                'page_number': 1, 'size': 5, 'count': 0, 'src': [],
            },
            'likes': {
                'type': 'likes',
                # Collection IDs derive from the original entry's origin.
                'id': 'http://nodebbbb/api/authors/222/entries/293/likes',
                'web': 'http://nodebbbb/authors/222/entries/293',
                'page_number': 1, 'size': 50, 'count': 0, 'src': [],
            },
            'published': '2015-03-09T13:07:04+00:00', 'visibility': 'FRIENDS',
        }
        self.assertEqual(parse_datetime(actual['published']), parse_datetime(expected['published']))
        # DRF renders UTC with Z; the example's +00:00 is the same instant.
        actual['published'] = expected['published']
        self.assertEqual(actual, expected)
        for kind in ('comments', 'likes'):
            collection = self.client.get(self.path + '/' + kind)
            self.assertEqual(collection.status_code, 200)
            self.assertEqual(collection.json(), actual[kind])

    @patch('social.utils.HOST_PREFIX', 'http://nodebbbb/')
    def test_nonfriends_and_one_way_followers_cannot_read_entry_or_collections(self):
        Following.objects.create(follower=self.stranger.id, following=self.author.id, accepted=True)
        for user in (None, self.stranger):
            if user:
                self.client.force_login(user)
            else:
                self.client.logout()
            for suffix in ('', '/comments', '/likes'):
                with self.subTest(user=user, suffix=suffix):
                    self.assertEqual(self.client.get(self.path + suffix).status_code, 404)
        # Without an authorized requester, standalone serialization exposes only
        # collection identity metadata, never counts or contents.
        data = EntrySerializer(self.entry).data
        for kind in ('comments', 'likes'):
            self.assertEqual(set(data[kind]), {'type', 'id', 'web'})
