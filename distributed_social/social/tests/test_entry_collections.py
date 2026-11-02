from datetime import timedelta
from urllib.parse import urlsplit

from django.test import TestCase
from django.utils import timezone

from social.models import Author, Comment, Entry, Following, Like
from social.serializers import EntryReadSerializer, EntrySerializer
from social.entry_collections import web_url


class EntryCollectionTests(TestCase):
    def setUp(self):
        self.now = timezone.now()
        self.author = Author.objects.create_user(username='owner', display_name='Owner', is_active=True)
        self.remote = Author.objects.create_user(
            id='https://remote.example/api/authors/reviewer', username='reviewer',
            display_name='Reviewer', profile_image='https://remote.example/image.png',
            github='https://github.com/reviewer',
        )
        self.entry = Entry.objects.create(author=self.author.id, title='Unicode Þā', content='Content',
                                          contentType='text/plain', description='Brief description')

    def populate(self):
        self.comments = [Comment.objects.create(
            entry=self.entry.id, author=self.remote.id, comment=f'Comment {i}',
            contentType='text/markdown', published=self.now + timedelta(seconds=i),
        ) for i in range(7)]
        self.likes = [Like.objects.create(
            author=self.remote.id,
            object=self.entry.id if i % 2 else web_url(self.entry.id),
            published=self.now + timedelta(seconds=i),
        ) for i in range(53)]
        self.comment_like = Like.objects.create(author=self.author.id, object=self.comments[-1].id)

    def detail(self):
        return self.client.get(urlsplit(self.entry.id).path)

    def test_complete_nested_entry_shape_and_counts(self):
        self.populate()
        data = self.detail().json()
        self.assertEqual(set(data), {'type', 'title', 'id', 'web', 'description', 'contentType',
                                    'content', 'author', 'comments', 'likes', 'published', 'visibility'})
        self.assertEqual(data['type'], 'entry')
        self.assertEqual(data['id'], self.entry.id)
        self.assertEqual(data['web'], web_url(self.entry.id))
        self.assertEqual(data['title'], 'Unicode Þā')
        for kind, count, size in (('comments', 7, 5), ('likes', 53, 50)):
            collection = data[kind]
            self.assertEqual(set(collection), {'type', 'web', 'id', 'page_number', 'size', 'count', 'src'})
            self.assertEqual(collection['type'], kind)
            self.assertEqual(collection['id'], self.entry.id + '/' + kind)
            self.assertEqual(collection['web'], web_url(self.entry.id))
            self.assertEqual(collection['count'], count)
            self.assertEqual(collection['size'], size)
            self.assertEqual(collection['page_number'], 1)
            self.assertEqual(len(collection['src']), size)
        comment = data['comments']['src'][0]
        self.assertEqual(set(comment), {'type', 'author', 'comment', 'contentType', 'published', 'id', 'entry', 'web', 'likes'})
        self.assertEqual(comment['id'], self.comments[-1].id)
        self.assertEqual(comment['web'], web_url(self.entry.id))
        self.assertEqual(comment['likes']['count'], 1)
        self.assertEqual(comment['likes']['id'], self.comments[-1].id + '/likes')
        self.assertEqual(comment['likes']['src'][0]['id'], self.comment_like.id)
        self.assertEqual(comment['author'], {
            'type': 'author', 'id': self.remote.id, 'web': web_url(self.remote.id),
            'host': 'https://remote.example/api/', 'displayName': 'Reviewer',
            'github': 'https://github.com/reviewer', 'profileImage': 'https://remote.example/image.png',
        })
        like = data['likes']['src'][0]
        self.assertEqual(set(like), {'type', 'author', 'published', 'id', 'object'})
        self.assertEqual(like['type'], 'like')
        self.assertEqual(like['id'], self.likes[-1].id)
        self.assertEqual(like['object'], self.likes[-1].object)

    def test_empty_collections_and_unlisted_entries(self):
        self.entry.visibility = 'UNLISTED'
        self.entry.save()
        data = self.detail().json()
        for kind in ('comments', 'likes'):
            self.assertEqual(data[kind]['count'], 0)
            self.assertEqual(data[kind]['src'], [])
        self.assertEqual(EntrySerializer(self.entry).data, EntryReadSerializer(self.entry).data)

    def test_collection_urls_page_through_results_and_validate_sizes(self):
        self.populate()
        data = self.detail().json()
        comments = self.client.get(urlsplit(data['comments']['id']).path, {'page': 2}).json()
        self.assertEqual(comments['page_number'], 2)
        self.assertEqual(comments['count'], 7)
        self.assertEqual([c['id'] for c in comments['src']], [c.id for c in reversed(self.comments[:2])])
        likes_url = urlsplit(data['likes']['id']).path
        likes = self.client.get(likes_url, {'page': 2}).json()
        self.assertEqual(len(likes['src']), 3)
        self.assertEqual(likes['count'], 53)
        self.assertEqual(self.client.get(likes_url, {'size': 999}).json()['size'], 100)
        for params in ({'page': 0}, {'size': -1}, {'size': 'invalid'}):
            self.assertEqual(self.client.get(likes_url, params).status_code, 400)
        local_comment = Comment.objects.create(author=self.author.id, entry=self.entry.id,
                                               comment='Local comment', contentType='text/plain')
        local_like = Like.objects.create(author=self.remote.id, object=local_comment.id)
        comment_likes_url = urlsplit(local_comment.id + '/likes').path
        self.assertEqual(self.client.get(comment_likes_url).json()['src'][0]['id'], local_like.id)

    def test_private_collections_require_entry_access(self):
        self.populate()
        self.entry.visibility = 'FRIENDS'
        self.entry.save()
        metadata = EntrySerializer(self.entry).data
        for kind in ('comments', 'likes'):
            self.assertEqual(set(metadata[kind]), {'id', 'type', 'web'})
            self.assertEqual(self.client.get(urlsplit(metadata[kind]['id']).path).status_code, 404)
        self.assertEqual(self.detail().status_code, 404)
        self.client.force_login(self.author)
        self.assertEqual(self.detail().json()['comments']['count'], 7)
        friend = Author.objects.create_user(username='friend', display_name='Friend', is_active=True)
        Following.objects.create(follower=friend.id, following=self.author.id, accepted=True)
        Following.objects.create(follower=self.author.id, following=friend.id, accepted=True)
        self.client.force_login(friend)
        self.assertEqual(self.detail().json()['likes']['count'], 53)
        self.entry.visibility = 'DELETED'
        self.entry.save()
        self.assertEqual(self.client.get(urlsplit(self.entry.id + '/comments').path).status_code, 404)
        self.assertEqual(self.client.get(urlsplit(self.comments[-1].id + '/likes').path).status_code, 404)

    def test_list_previews_have_constant_query_count(self):
        self.populate()
        entries = [self.entry]
        for i in range(4):
            entry = Entry.objects.create(author=self.author.id, title=str(i), content='Content', contentType='text/plain')
            Comment.objects.create(entry=entry.id, author=self.remote.id, comment='Hi', contentType='text/plain')
            Like.objects.create(object=entry.id, author=self.remote.id)
            entries.append(entry)
        with self.assertNumQueries(3):  # comments, all likes, all authors
            data = EntryReadSerializer(entries, many=True).data
        self.assertEqual(len(data), 5)
        self.assertEqual(data[0]['likes']['count'], 53)
        self.assertEqual(len(data[0]['comments']['src']), 5)

    def test_nested_collection_input_does_not_create_rows(self):
        payload = EntrySerializer(self.entry).data
        payload['comments']['src'] = [{'comment': 'Injected'}]
        serializer = EntrySerializer(self.entry, data=payload)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        self.assertFalse(Comment.objects.exists())
        self.assertFalse(Like.objects.exists())
