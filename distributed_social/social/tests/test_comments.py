
from urllib.parse import quote

from django.test import TestCase

from social.models import Author, Entry, Comment, Like, Following, ContentType
from social import comments

# Test setup
class CommentTestBase(TestCase):
    """Common authors, entry, comment, and helper methods."""

    def setUp(self):
        self.alice = Author.objects.create_user(
            username="alice",
            password="password",
            display_name="alice",
            is_active=True
        )

        self.bob = Author.objects.create_user(
            username="bob",
            password="password",
            display_name="bob",
            is_active=True
        )

        self.cam = Author.objects.create_user(
            username="cam",
            password="password",
            display_name="cam",
            is_active=True
        )

        self.content_type = ContentType.choices[0][0]

        self.entry = Entry.objects.create(
            author=self.alice.id,
            contentType=self.content_type,
            content="Hello world",
            title="My first post",
            visibility="PUBLIC"
        )

        self.comment = Comment.objects.create(
            author=self.bob.id,
            entry=self.entry.id,
            contentType=self.content_type,
            comment=":)"
        )

    def make_friends(self, author1, author2):
        """Create accepted follow relationships in both directions."""
        Following.objects.create(
            follower=author1.id,
            following=author2.id,
            accepted=True
        )

        Following.objects.create(
            follower=author2.id,
            following=author1.id,
            accepted=True
        )

    def comments_url(self, entry_id):
        """URL for retrieving comments on an entry."""
        return f"/api/entries/{quote(entry_id, safe='')}/comments/"

    def create_comment_url(self, entry_id):
        """URL for creating a comment on an entry."""
        return f"/api/entries/{quote(entry_id, safe='')}/comments/create/"

    def like_url(self, comment_id):
        """URL for liking a comment."""
        return f"/api/comments/{quote(comment_id, safe='')}/likes/"

# Unit tests for comment functions
class CommentHelperTests(CommentTestBase):

    def test_retrieve_comments_on_public_entry(self):
        """Comments on public entries can be retrieved."""
        result = comments.get_comments(self.cam.id, self.entry.id)

        self.assertEqual(result.count(), 1)
        self.assertEqual(result.first().comment, ":)")

    def test_owner_can_retrieve_friends_entry_comments(self):
        """The entry owner can retrieve comments on their friends-only entry."""
        self.entry.visibility = "FRIENDS"
        self.entry.save()

        result = comments.get_comments(self.alice.id, self.entry.id)

        self.assertEqual(result.count(), 1)

    def test_friend_can_retrieve_friends_entry_comments(self):
        """A mutual friend can retrieve comments on a friends-only entry."""
        self.entry.visibility = "FRIENDS"
        self.entry.save()
        self.make_friends(self.alice, self.cam)

        result = comments.get_comments(self.cam.id, self.entry.id)

        self.assertEqual(result.count(), 1)

    def test_non_friend_cannot_retrieve_friends_entry_comments(self):
        """A non-friend cannot retrieve comments on a friends-only entry."""
        self.entry.visibility = "FRIENDS"
        self.entry.save()

        with self.assertRaises(ValueError):
            comments.get_comments(self.cam.id, self.entry.id)

    def test_deleted_entry_comments_cannot_be_retrieved(self):
        """Comments on deleted entries cannot be retrieved."""
        self.entry.visibility = "DELETED"
        self.entry.save()

        with self.assertRaises(ValueError):
            comments.get_comments(self.cam.id, self.entry.id)

    def test_retrieve_comments_for_nonexistent_entry(self):
        """Retrieving comments for a nonexistent entry raises an error."""
        with self.assertRaises(ValueError):
            comments.get_comments(
                self.cam.id,
                "http://localhost:8000/missing-entry"
            )

    def test_user_can_like_another_authors_comment(self):
        """A user can like another author's comment."""
        result, created = comments.like_comment(
            self.cam.id,
            self.comment.id
        )

        self.assertTrue(created)
        self.assertEqual(result.author, self.cam.id)
        self.assertEqual(result.object, self.comment.id)

    def test_cannot_like_nonexistent_comment(self):
        """Liking a nonexistent comment raises an error."""
        with self.assertRaises(Comment.DoesNotExist):
            comments.like_comment(
                self.cam.id,
                "http://localhost:8000/api/comments/nonexistent/"
            )

    def test_liking_same_comment_twice_does_not_create_duplicate(self):
        """Liking the same comment twice does not create another Like."""
        first_like, first_created = comments.like_comment(
            self.cam.id,
            self.comment.id
        )

        second_like, second_created = comments.like_comment(
            self.cam.id,
            self.comment.id
        )

        self.assertTrue(first_created)
        self.assertFalse(second_created)
        self.assertEqual(first_like.id, second_like.id)
        self.assertEqual(
            Like.objects.filter(
                author=self.cam.id,
                object=self.comment.id
            ).count(),
            1
        )

# API tests for retrieving, creating, and liking comments
class CommentAPITests(CommentTestBase):

    
    # GET: retrieve comments
    def test_get_comments_on_public_entry(self):
        """An authenticated user can retrieve comments on a public entry."""
        self.client.force_login(self.cam)

        response = self.client.get(self.comments_url(self.entry.id))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["comment"], ":)")

    def test_owner_can_get_friends_entry_comments(self):
        """The entry owner can retrieve comments on their friends-only entry."""
        self.entry.visibility = "FRIENDS"
        self.entry.save()

        self.client.force_login(self.alice)

        response = self.client.get(self.comments_url(self.entry.id))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)

    def test_friend_can_get_friends_entry_comments(self):
        """A mutual friend can retrieve comments on a friends-only entry."""
        self.entry.visibility = "FRIENDS"
        self.entry.save()
        self.make_friends(self.alice, self.cam)

        self.client.force_login(self.cam)

        response = self.client.get(self.comments_url(self.entry.id))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)

    def test_non_friend_cannot_get_friends_entry_comments(self):
        """A non-friend cannot retrieve comments on a friends-only entry."""
        self.entry.visibility = "FRIENDS"
        self.entry.save()

        self.client.force_login(self.cam)

        response = self.client.get(self.comments_url(self.entry.id))

        self.assertEqual(response.status_code, 404)

    def test_cannot_get_comments_on_deleted_entry(self):
        """Comments on deleted entries cannot be retrieved."""
        self.entry.visibility = "DELETED"
        self.entry.save()

        self.client.force_login(self.cam)

        response = self.client.get(self.comments_url(self.entry.id))

        self.assertEqual(response.status_code, 404)

    def test_get_comments_for_nonexistent_entry(self):
        """A nonexistent entry returns 404."""
        self.client.force_login(self.cam)

        response = self.client.get(
            self.comments_url("http://localhost:8000/missing-entry")
        )

        self.assertEqual(response.status_code, 404)

    def test_unauthenticated_user_cannot_get_comments(self):
        """Unauthenticated users cannot retrieve comments."""
        response = self.client.get(self.comments_url(self.entry.id))

        self.assertIn(response.status_code, [401, 403])


    # POST: create comments
    def test_create_comment(self):
        """An authenticated user can create a comment."""
        self.client.force_login(self.cam)

        response = self.client.post(
            self.create_comment_url(self.entry.id),
            {
                "comment": "Hello Alice!",
                "contentType": self.content_type
            }
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["comment"], "Hello Alice!")
        self.assertEqual(response.data["author"]["id"], self.cam.id)
        self.assertEqual(Comment.objects.count(), 2)

    def test_create_comment_without_content(self):
        """A comment cannot be created without comment content."""
        self.client.force_login(self.cam)

        response = self.client.post(
            self.create_comment_url(self.entry.id),
            {"contentType": self.content_type}
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(Comment.objects.count(), 1)

  
    # POST: like comments
    def test_like_another_authors_comment(self):
        """A user can like another author's comment."""
        self.client.force_login(self.cam)

        response = self.client.post(self.like_url(self.comment.id))

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["author"]["id"], self.cam.id)
        self.assertEqual(response.data["object"], self.comment.id)
        self.assertEqual(Like.objects.count(), 1)

    def test_cannot_like_nonexistent_comment(self):
        """Liking a nonexistent comment returns 404."""
        self.client.force_login(self.cam)

        response = self.client.post(
            self.like_url("http://localhost:8000/missing-comment")
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(Like.objects.count(), 0)

    def test_like_same_comment_twice(self):
        """Liking the same comment twice does not create duplicates."""
        self.client.force_login(self.cam)

        response1 = self.client.post(self.like_url(self.comment.id))
        response2 = self.client.post(self.like_url(self.comment.id))

        self.assertEqual(response1.status_code, 201)
        self.assertEqual(response2.status_code, 200)
        self.assertEqual(Like.objects.count(), 1)
