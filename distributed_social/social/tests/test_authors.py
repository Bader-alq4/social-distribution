from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from social.models import API_PREFIX, AUTHORS_PREFIX, HOST_PREFIX, Author, Comment, Entry, Like
from django.conf import settings


class AuthorTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = Author.objects.create_user(
            username='owner', display_name='Owner', password='test-password',
            is_active=True, description='Owner bio',
            profile_image='https://example.com/owner.png',
            github='https://github.com/owner',
        )
        cls.other = Author.objects.create_user(
            username='other', display_name='Other', password='test-password',
            is_active=True,
        )
        now = timezone.now()
        entries = [
            ('Old public', 'PUBLIC', 3),
            ('New public', 'PUBLIC', 1),
            ('Friends entry', 'FRIENDS', 2),
            ('Unlisted entry', 'UNLISTED', 2),
            ('Deleted entry', 'DELETED', 2),
        ]
        for title, visibility, days_ago in entries:
            Entry.objects.create(
                author=cls.owner.id, title=title, content='content',
                contentType='text/plain', visibility=visibility,
                published=now - timedelta(days=days_ago),
            )

    def setUp(self):
        self.profile_url = reverse('authorprofile', args=[self.owner.serial])
        self.api_url = reverse('api_authorprofile', args=[self.owner.serial])

    def test_consistent_identity(self):
        """User story: As an author, I want a consistent identity per node, so that
        URLs to me/my entries are predictable and don't stop working."""
        # the ID is a full URL on this node, ending in the author's serial
        self.assertTrue(self.owner.id.startswith(HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX))
        self.assertEqual(self.owner.id.split('/')[-1], self.owner.serial)
        self.assertNotEqual(self.owner.id, self.other.id)
        self.assertEqual(self.client.get(self.api_url).json()['id'], self.owner.id)

        # the ID stays the same after editing, even if a new one is sent
        self.client.force_login(self.owner)
        self.client.put(
            self.api_url, {'id': 'http://evil.example/api/authors/x', 'displayName': 'Renamed'},
            content_type='application/json',
        )
        self.assertEqual(self.client.get(self.api_url).json()['id'], self.owner.id)
        self.assertEqual(Author.objects.count(), 2)

    def test_public_profile_page(self):
        """User story: As an author, I want a public page with my profile
        information, so that I can link people to it."""
        response = self.client.get(self.profile_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Owner')
        self.assertContains(response, 'Owner bio')
        self.assertContains(response, 'https://github.com/owner')
        self.assertContains(response, 'src="https://example.com/owner.png"')

        data = self.client.get(self.api_url).json()
        self.assertEqual(data['type'], 'author')
        self.assertEqual(data['displayName'], 'Owner')

        response = self.client.get(reverse('authorprofile', args=['does-not-exist']))
        self.assertEqual(response.status_code, 404)

    def test_profile_shows_public_entries_most_recent_first(self):
        """User story: As an author, I want my profile page to show my public
        entries (most recent first), so they can decide if they want to follow me."""
        response = self.client.get(self.profile_url)
        content = response.content.decode()
        self.assertLess(content.index('New public'), content.index('Old public'))
        self.assertNotContains(response, 'Friends entry')
        self.assertNotContains(response, 'Unlisted entry')
        self.assertNotContains(response, 'Deleted entry')

    def test_edit_profile(self):
        """User story: As an author, I want to be able to edit my profile: name,
        description, picture, and GitHub."""
        # other authors can't edit the profile
        self.client.force_login(self.other)
        response = self.client.put(
            self.api_url, {'displayName': 'Hacked'}, content_type='application/json',
        )
        self.assertEqual(response.status_code, 403)

        self.client.force_login(self.owner)
        response = self.client.put(
            self.api_url,
            {
                'displayName': 'New Name',
                'profileImage': 'https://example.com/new.png',
                'github': 'https://github.com/newname',
            },
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.display_name, 'New Name')
        self.assertEqual(self.owner.profile_image, 'https://example.com/new.png')
        self.assertEqual(self.owner.github, 'https://github.com/newname')

    def test_manage_profile_in_browser(self):
        """User story: As an author, I want to be able to use my web browser to
        manage my profile, so I don't have to use a clunky API."""
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(self.profile_url), 'Edit Profile')
        edit_url = reverse('editprofile', args=[self.owner.serial])
        self.assertEqual(self.client.get(edit_url).status_code, 200)

        response = self.client.post(
            reverse('api_editprofile', args=[self.owner.serial]),
            {
                'display_name': 'Browser Name', 'description': 'Browser bio',
                'profile_image': 'https://example.com/browser.png',
                'github': 'https://github.com/browser',
            },
        )
        self.assertRedirects(response, self.profile_url)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.display_name, 'Browser Name')
        self.assertEqual(self.owner.description, 'Browser bio')


    def test_list_authors_paginated(self):
        """User story: As a node admin, I want to host multiple authors on my node,
        so I can have a friendly online community."""
        Author.objects.create_user(username='pending', display_name='Pending', is_active=False)
        url = reverse('api_authors')

        # every active author is listed, oldest account first; unapproved ones are hidden
        data = self.client.get(url).json()
        self.assertEqual(data['type'], 'authors')
        self.assertEqual([a['displayName'] for a in data['authors']], ['Owner', 'Other'])

        # page and size pick which authors come back
        data = self.client.get(url, {'page': 2, 'size': 1}).json()
        self.assertEqual([a['id'] for a in data['authors']], [self.other.id])

        # a page past the end is empty, and bad values fall back to the defaults
        self.assertEqual(self.client.get(url, {'page': 5, 'size': 1}).json()['authors'], [])
        self.assertEqual(len(self.client.get(url, {'page': 'x', 'size': 'y'}).json()['authors']), 2)

    def test_objects_identified_by_full_node_url(self):
        """As a node admin, I want the API objects (authors, entries, etc.)
          to be identified by their full URL, to prevent collisions with other node's numbering schemes."""

        # host comes from this node's configuration, not the request
        self.assertEqual(HOST_PREFIX, settings.NODE_HOST)

        # every object's ID is a full URL that starts with this node's address
        entry = Entry.objects.filter(author=self.owner.id).first()
        comment = Comment.objects.create(
            author=self.other.id, entry=entry.id, comment='hi', contentType='text/plain',
        )
        like = Like.objects.create(author=self.other.id, object=entry.id)
        self.assertTrue(self.owner.id.startswith(HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX))
        self.assertTrue(entry.id.startswith(self.owner.id + '/entries/'))
        self.assertTrue(comment.id.startswith(self.other.id + '/commented/'))
        self.assertTrue(like.id.startswith(self.other.id + '/liked/'))

        # two authors on the same node never share an ID
        self.assertNotEqual(self.owner.id, self.other.id)

        # the API returns the same full URLs
        data = self.client.get(self.api_url).json()
        self.assertEqual(data['id'], self.owner.id)
        self.assertEqual(data['host'], HOST_PREFIX + API_PREFIX)
        self.assertTrue(data['web'].startswith(HOST_PREFIX))
