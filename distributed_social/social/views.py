import base64
import re
from urllib.parse import urlsplit
from django.shortcuts import get_object_or_404, redirect, render
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib import messages
from django.views.decorators.http import require_http_methods, require_POST
from .forms import SignUpForm
from django.core.exceptions import PermissionDenied
from .models import Author, Entry, HOST_PREFIX, API_PREFIX, AUTHORS_PREFIX, Comment, Like
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from django.db.models import Q


from django.utils import timezone
from django.http import HttpResponseForbidden, Http404, HttpResponseNotAllowed 
from .serializers import (
    AuthorSerializer,
    EntrySerializer,
    EntryWriteSerializer,
    FollowingSerializer,
    NestedAuthorField,
    EntryReadSerializer,
    CommentSerializer,
    LikeSerializer,
)
from . import follows, comments, likes
from django.http import HttpResponse
from django.core.paginator import Paginator
from .models import Entry, Following, VisibilityType, ContentType
from .utils import rebuild_fqid, rebuild_author_fqid, serial_from_fqid, normalize_fqid
from .visibility import visible_to, can_view_entry, is_local, available_copies
from .entry_federation import deliver_entry, sync_edited_entry
from . import entry_federation
from . import activity_federation


class IsLocalAuthor(IsAuthenticated):
    def has_permission(self, request, view):
        return super().has_permission(request, view) and not getattr(request.user, 'is_node', False)



# Create your views here.

@require_http_methods(['GET', 'POST'])
def signup(request):
    form = SignUpForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(
            request,
            'Your account has been created. An administrator must approve it before you can log in.',
        )
        return redirect('login')
    return render(request, 'signup.html', {'form': form})

def index(request):

    remote_ids=[]
    for remote in entry_federation.fetch_remote_authors():
        entry_federation.import_author(remote)
        remote_ids.append(remote['id'].rstrip('/'))

    local_prefix = HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX
    authors = Author.objects.filter(
        Q(id__startswith=local_prefix, is_active=True) | Q(id__in=remote_ids)
    ).order_by('date_joined', 'id')

    for author in authors:
        author.is_remote = not author.id.startswith(local_prefix)
        if author.is_remote:
            author.node = urlsplit(author.id).hostname.split('.')[0]

    show_admin_link = False
    if request.user.pk is not None:
        pk = request.user.pk
        if Author.objects.get(pk=pk).is_superuser:
            show_admin_link = True
    return render(request, 'index.html', {'authors': authors, 'show_admin_link': show_admin_link})

def authorprofile(request, id):
    """Render author `id`'s profile page with their entries, most recent first"""
    # build the author's full URL ID from the serial in the URL
    author = Author.objects.filter(id=HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id).first()
    if author is None:
        author = get_object_or_404(Author, username=id, username__startswith='imported_')
    # show the owner all their non-deleted entries
    requester, is_admin = get_requester_and_admin(request)
    entries = visible_to(Entry.objects.filter(author=author.id), requester, is_admin).order_by('-published')

    # get the serial number from each entry's full URL ID
    for entry in entries:
        entry.serial = entry.id.rstrip("/").split("/")[-1]

    context = {'author': author, 'entries': entries, 'is_remote': not is_local(author.id)}

    if request.user.is_authenticated:
        if request.user.id == author.id:
            # the owner sees who follows them, who they follow, and their friends
            context['followers'] = authors_for_display(list(follows.followers(author.id)))
            context['following'] = authors_for_display(list(follows.following(author.id)))
            context['friends'] = authors_for_display(list(follows.friends(author.id)))
            context['following_ids'] = set(follows.following(author.id))
            context['remote_authors'] = [
                dict(remote, node=node_label(remote["id"]))
                for remote in entry_federation.fetch_remote_authors()
                if remote["id"].rstrip("/") not in context['following_ids']
            ]
        else:
            # other authors see a Follow / Unfollow button
            context['follow_state'] = follows.follow_state(request.user.id, author.id)
    
    return render(request, 'authorprofile.html', context)

@login_required
def editprofile(request, id):
    """Render the edit profile form for author `id`, only for that author"""
    # build the author's full URL ID from the serial in the URL
    author = get_object_or_404(Author, id=HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id)

    # logged in authors can't edit someone else's profile
    if request.user.pk != author.pk:
        raise PermissionDenied
    return render(request, 'editprofile.html', {'author': author})

@api_view(['GET', 'PUT'])
def api_authorprofile(request, id):
    """
    GET: return author `id` as a spec-format author object
    PUT: update author `id`'s profile, only allowed for that author
    """
    if request.method == 'GET':
        # build the author's full URL ID from the serial in the URL
        author = get_object_or_404(Author, id=HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id)
        serializer = AuthorSerializer(author)
        return Response(serializer.data)

    if request.method == 'PUT':
        author = get_object_or_404(Author, id=HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id)

        # only the logged in author can edit their own profile
        if request.user.pk != HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id:
            return Response({"detail": "You can only edit your own profile."}, status=status.HTTP_403_FORBIDDEN)

        # partial=True only updates the fields that were sent
        data = request.data.copy()
        data.pop("id", None)
        serializer = AuthorSerializer(author, data=data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

@api_view(['GET'])
def api_authors(request):
    """GET: return a page of the active authors on this node, using the
    `page` and `size` query parameters (defaults 1 and 10)"""
    # only local authors that have been approved by an admin
    authors = Author.objects.filter(
        id__startswith=HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX, is_active=True,
    ).order_by('date_joined', 'id')

    # fall back to the defaults if page or size aren't positive numbers
    try:
        size = max(int(request.query_params.get('size', 10)), 1)
    except ValueError:
        size = 10
    try:
        page = max(int(request.query_params.get('page', 1)), 1)
    except ValueError:
        page = 1

    # a page past the end is empty instead of repeating the last page
    paginator = Paginator(authors, size)
    page_authors = paginator.page(page).object_list if page <= paginator.num_pages else []

    return Response({
        "type": "authors",
        "authors": AuthorSerializer(page_authors, many=True).data,
    })

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def inbox(request, serial):
    if not getattr(request.user, 'is_node', False):
        return Response({"detail": "Only nodes can post to the inbox."}, status=status.HTTP_403_FORBIDDEN)

    # the author must live on this node
    author_id = HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + serial
    get_object_or_404(Author, id=author_id)

    data = request.data if isinstance(request.data, dict) else {}
    node_host = request.auth.api_base_url  # the node that sent this
    kind = str(data.get('type', '')).lower()

    try:
        if kind == 'entry':
            entry_federation.store_remote_entry(data, node_host, author_id)
        elif kind == 'follow':
            entry_federation.store_follow_request(data, node_host, author_id)
        elif kind in ('comment', 'like'):
            activity, created = activity_federation.store_activity(data, node_host, recipient=author_id)
            if created:
                activity_federation.deliver_activity(activity)
        else:
            return Response({"detail": "Unsupported type."}, status=status.HTTP_400_BAD_REQUEST)
    except entry_federation.RemoteEntryError as error:
        return Response({"detail": str(error)}, status=status.HTTP_400_BAD_REQUEST)

    return Response(status=status.HTTP_200_OK)

def api_returnentries(request, id):
    author = get_object_or_404(Author, id=HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id)

    if request.method == 'POST':
        # only the logged in author can create entries under their account
        if not request.user.is_authenticated:
            return Response({"detail": "Authentication required."}, status=status.HTTP_401_UNAUTHORIZED)

        # prevents an author from creating posts under someone else's account
        if request.user.id != author.id:
            return Response({"detail": "You cannot create entries for another author."}, status=status.HTTP_403_FORBIDDEN)

        # validate the submitted fields using the serializer
        serializer = EntryWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        # save entry inlcluding the logged in author user id
        entry = serializer.save(author=request.user.id)
        
        # send the new entry to remote followers/friends once it's saved
        deliver_entry(entry)


        # return the response
        return Response(EntrySerializer(entry, context={'request': request}).data, status=status.HTTP_201_CREATED)

    # GET returns all the author's public entries
    entries = Entry.objects.filter(author=author.id,visibility="PUBLIC").order_by('-published')
    serializer = EntrySerializer(entries, many=True, context={'request': request})
    return Response(serializer.data)

def api_updateentry(request, id, entry_id):
    # find the entry using its full URL ID
    author_id = HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id
    entry_id = author_id + "/entries/" + entry_id

    entry = get_object_or_404(Entry, id=entry_id)

    # only logged in authors can edit entries
    if not request.user.is_authenticated:
        return Response({"detail": "Authentication required."}, status=status.HTTP_401_UNAUTHORIZED)

    # authors can only edit their own entries
    if request.user.id != entry.author:
        return Response({"detail": "You cannot modify another author's entry."}, status=status.HTTP_403_FORBIDDEN)

    # deleted entries cant be edited or deleted again
    if entry.visibility == "DELETED":
        return Response(
            {"detail": "Entry not found."},
            status=status.HTTP_404_NOT_FOUND
        )

    # soft delete the entry so it stays in the database.
    if request.method == 'DELETE':
        if entry.visibility == 'DELETED':
            return Response(
                {"detail": "Entry not found."},
                status=status.HTTP_404_NOT_FOUND
            )

        entry.visibility = 'DELETED'
        entry.save()

        # notify remote nodes that the entry was deleted
        sync_edited_entry(entry)

        return Response(status=status.HTTP_204_NO_CONTENT)

    # PUT updates the entry with the new data
    serializer = EntryWriteSerializer(entry, data=request.data)
    serializer.is_valid(raise_exception=True)

    entry = serializer.save(updated=timezone.now())

    # send the edited entry to remote nodes
    # calls federation after an API edit or delete
    sync_edited_entry(entry)

    # return the updated entry
    return Response(EntrySerializer(entry, context={'request': request}).data, status=status.HTTP_200_OK)

@api_view(['POST'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def api_editprofile(request, id):
    """POST: update the profile of author `id` from the edit profile form, then
    redirect back to their profile page. Only the logged in author can edit
    their own profile."""
    # build the author's full URL ID from the serial in the URL
    author = get_object_or_404(Author, id=HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id)

    # logged in authors can't edit someone else's profile
    if request.user.pk != author.pk:
        raise PermissionDenied

    author.display_name = request.POST['display_name']
    author.description = request.POST['description']
    author.profile_image = request.POST['profile_image']
    author.github = request.POST['github']
    author.save()
    return redirect('authorprofile', id=author.serial)



# Follows views
# AUTHOR_SERIAL is the uuid paart of a local author's id
# FOREIGN_AUTHOR_FQID is a full author id, percent-encoded in the URL.
def author_json(author_id):
    """Author object in spec format, using serializer"""
    return NestedAuthorField().to_representation(author_id)
    
def get_owner(request, serial):
    """
    Return the local author for AUTHOR_SERIAL, but only if the logged in user is that author (authentication)
    Returns (author, None) or (None, error message)
    """
    author_id = HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + serial
    author = get_object_or_404(Author, id=author_id)
    
    if request.user.id != author_id:
        error = Response(
            {"detail": "You can only manage your own follows."},
            status=status.HTTP_403_FORBIDDEN,
        )
        return (None, error)
    return author, None

@api_view(["GET", "PUT", "DELETE"])
@permission_classes([IsAuthenticated])
def following_detail(request, serial, foreign_fqid):
    """
    GET: check if AUTHOR_SERIAL is following FOREIGN_AUTHOR_FQID
    PUT: sends a follow request to FOREIGN_AUTHOR_FQID
    DELETE: unfollow FOREIGN_AUTHOR_FQID
    """
    foreign_fqid = normalize_fqid(foreign_fqid)
    if getattr(request.user, 'is_node', False) and request.method == 'DELETE':
        return remove_node_relationship(request, serial, foreign_fqid, 'following')
    author, error = get_owner(request, serial)
    if error:
        return error
    
    if request.method == "GET":
        if follows.is_following(author.id, foreign_fqid):
            return Response(author_json(foreign_fqid))
        return Response(status=status.HTTP_404_NOT_FOUND)
    
    if request.method == "PUT":
        if is_local(foreign_fqid):
            return follow_local_author(author, foreign_fqid)
        return follow_remote_author(author, foreign_fqid)
    
    if not is_local(foreign_fqid):
        entry_federation.notify_relationship_removal(foreign_fqid, 'followers', author.id)
    if follows.unfollow(author.id, foreign_fqid):
        return Response(status=status.HTTP_204_NO_CONTENT)
    return Response(status=status.HTTP_404_NOT_FOUND)

def remove_node_relationship(request, serial, foreign_fqid, collection):
    try:
        entry_federation.validate_author({'id': foreign_fqid}, request.auth.api_base_url)
    except entry_federation.RemoteEntryError as error:
        return Response({'detail': str(error)}, status=403)
    author = get_object_or_404(Author, id=rebuild_author_fqid(serial))
    if collection == 'following':
        follows.unfollow(author.id, foreign_fqid)
    else:
        follows.remove_follower(author.id, foreign_fqid)
    return Response(status=status.HTTP_204_NO_CONTENT)


def follow_local_author(author, foreign_fqid):
    """PUT on following_detail for an author on this node: a pending request"""
    if not Author.objects.filter(id=foreign_fqid).exists():
        return Response({"detail": "No such author."}, status=status.HTTP_404_NOT_FOUND)
    try:
        follow, created = follows.request_follow(author.id, foreign_fqid)
    except ValueError as e:
        return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
    code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return Response(FollowingSerializer(follow).data, status=code)

def follow_remote_author(author, foreign_fqid):
    """
    PUT on following_detail for an author on another node
    Spe: our node sends the follow request to their inbox, and can treat the author as followed without waiting for an answer
    """
    profile = entry_federation.fetch_remote_author(foreign_fqid)
    if profile is None:
        return Response({"detail": "No such author."}, status=status.HTTP_404_NOT_FOUND)
    
    # keep a local copy of their profile so they show by name in our lists
    entry_federation.import_author(profile)
    
    follow, created = follows.request_follow(author.id, foreign_fqid, accepted=True)
    # pass their profile so the follow request has their full author object, with their own host
    data = FollowingSerializer(follow, context={"authors": {foreign_fqid: profile}}).data
    
    if created and not entry_federation.post_to_inbox(entry_federation.inbox_for(foreign_fqid), data):
        follow.delete()
        return Response({"detail": "Could not reach the author's node."}, status=status.HTTP_502_BAD_GATEWAY)

    from .models import PendingFollowRemoval
    PendingFollowRemoval.objects.filter(remote_author=foreign_fqid, local_author=author.id,
                                       collection='followers').delete()
    
    code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return Response(data, status=code)

@login_required
@require_POST
def follow_by_id(request):
    """Follow form on profile: follow a remote author by their full id"""
    author_id = request.POST.get("author_id", "").strip().rstrip("/")
    response = follow_remote_author(request.user, author_id)
    if response.status_code >= 400:
        messages.error(request, response.data["detail"])
    return redirect("authorprofile", id=request.user.serial)

@api_view(["GET", "PUT", "DELETE"])
@permission_classes([IsAuthenticated])
def followers_detail(request, serial, foreign_fqid):
    """
    GET: check if FOREIGN_AUTHOR_FQID is a follower of AUTHOR_SERIAL
    PUT: approve FOREIGN_AUTHOR_FQID's follow request
    DELETE: deny the request, or remove the follower
    """
    foreign_fqid = normalize_fqid(foreign_fqid)
    if getattr(request.user, 'is_node', False) and request.method == 'DELETE':
        return remove_node_relationship(request, serial, foreign_fqid, 'followers')
    if request.method == "GET":
        # Spec: [local, remote], so any logged-in caller may check this
        author_id = HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + serial
        author = get_object_or_404(Author, id=author_id)
        if follows.is_following(foreign_fqid, author.id):
            return Response(author_json(foreign_fqid))
        return Response(status=status.HTTP_404_NOT_FOUND)
    
    author, error = get_owner(request, serial)
    if error:
        return error
    
    if request.method == "PUT":
        if follows.accept_follower(author.id, foreign_fqid):
            return Response(author_json(foreign_fqid))
        return Response(status=status.HTTP_404_NOT_FOUND)
    
    if not is_local(foreign_fqid):
        entry_federation.notify_relationship_removal(foreign_fqid, 'following', author.id)
    if follows.remove_follower(author.id, foreign_fqid):
        return Response(status=status.HTTP_204_NO_CONTENT)
    return Response(status=status.HTTP_404_NOT_FOUND)

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def follow_requests(request, serial):
    """GET: pending follow requests sent to AUTHOR_SERIAL"""
    author, error = get_owner(request, serial)
    if error:
        return error
    
    pending = follows.pending_request(author.id)
    return Response({
        "type": "follow_requests",
        "follow_requests": FollowingSerializer(pending, many=True).data,
    })

# Comments views
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def entry_comments_legacy(request, entry_id):
    try:
        visible_comments = comments.get_comments(
            request.user.id,
            entry_id
        )
    except ValueError as e:
        return Response(
            {"detail": str(e)},
            status=status.HTTP_404_NOT_FOUND
        )

    serializer = CommentSerializer(visible_comments, many=True)

    return Response(serializer.data, status=status.HTTP_200_OK)

@api_view(["POST"])
@permission_classes([IsLocalAuthor])
def create_comment(request, entry_id):
    content = request.data.get("comment")
    content_type = request.data.get("contentType")

    if not content or not content_type:
        return Response(
            {"detail": "Comment and contentType are required."},
            status=status.HTTP_400_BAD_REQUEST
        )

    if content_type not in dict(ContentType.choices):
        return Response(
            {"detail": "Invalid contentType."},
            status=status.HTTP_400_BAD_REQUEST
        )

    try:
        comment = comments.create_comment(
            request.user.id,
            entry_id,
            content,
            content_type
        )
    except ValueError as e:
        return Response(
            {"detail": str(e)},
            status=status.HTTP_404_NOT_FOUND
        )

    serializer = CommentSerializer(comment)

    return Response(serializer.data, status=status.HTTP_201_CREATED)

@api_view(["POST"])
@permission_classes([IsLocalAuthor])
def like_comment(request, comment_id):
    try:
        like, created = comments.like_comment(
            request.user.id,
            comment_id
        )
    except Comment.DoesNotExist as e:
        return Response(
            {"detail": str(e)},
            status=status.HTTP_404_NOT_FOUND
        )
    except ValueError as e:
        return Response(
            {"detail": str(e)},
            status=status.HTTP_400_BAD_REQUEST
        )

    serializer = LikeSerializer(like)

    code = status.HTTP_201_CREATED if created else status.HTTP_200_OK

    return Response(serializer.data, status=code)

def comment_section_page(request, id=None, entry_id=None, entry_fqid=None):
    """Render the comment section for an entry."""
    entry_fqid = normalize_fqid(entry_fqid) if entry_fqid else rebuild_fqid(id, entry_id)
    entry = get_object_or_404(Entry, pk=entry_fqid)

    requester, is_admin = get_requester_and_admin(request)
    if not can_view_entry(requester, entry, is_admin):
        raise Http404("Entry not found.")

    entry.author_serial = entry.author.rstrip("/").split("/")[-1]
    entry.entry_serial = entry.id.rstrip("/").split("/")[-1]

    comments_list = Comment.objects.filter(
        entry=entry_fqid
    ).order_by("-published")

    author_ids = [comment.author for comment in comments_list]
    authors = Author.objects.filter(id__in=author_ids)

    author_names = {
        author.id: author.display_name for author in authors
    }

    for comment in comments_list:
        comment.author_display_name = author_names.get(
            comment.author, comment.author
        )
        comment.likes_count = Like.objects.filter(
            object=comment.id
        ).count()

    return render(request, 'commentsection.html', {
        'entry': entry,
        'comments': comments_list,
    })

@login_required
@require_POST
def create_comment_page(request, id=None, entry_id=None, entry_fqid=None):
    if request.method == "POST":
        entry_fqid = normalize_fqid(entry_fqid) if entry_fqid else rebuild_fqid(id, entry_id)

        content = request.POST.get("comment")

        # Create the comment using existing helper
        try:
            comment = comments.create_comment(
                request.user.id,
                entry_fqid,
                content
            )
        except ValueError as e:
            return HttpResponse(str(e), status=400)
        # Then redirect back to the comment section
        return redirect('comment_section_fqid', entry_fqid=entry_fqid)

    # Handle invalid requests or missing comment text
    return HttpResponse("Invalid request", status=400)

@login_required
def like_comment_page(request, comment_id, id=None, entry_id=None, entry_fqid=None):
    if request.method != "POST":
        return HttpResponse("Invalid request", status=400)

    entry_fqid = normalize_fqid(entry_fqid) if entry_fqid else rebuild_fqid(id, entry_id)
    entry = get_object_or_404(Entry, pk=entry_fqid)

    requester, is_admin = get_requester_and_admin(request)
    if not can_view_entry(requester, entry, is_admin):
        raise Http404("Entry not found.")

    get_object_or_404(
        Comment,
        pk=comment_id,
        entry=entry_fqid
    )

    try:
        like, created = comments.like_comment(request.user.id, comment_id)
    except ValueError as e:
        return HttpResponse(str(e), status=400)

    return redirect(
        'comment_section_fqid',
        entry_fqid=entry_fqid
    )

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def following_list(request, serial):
    """GET: authors that AUTHOR_SERIAL is following"""
    author, error = get_owner(request, serial)
    if error:
        return error
    
    return Response({
        "type": "following",
        "following": [author_json(a) for a in follows.following(author.id)],
    })

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def followers_list(request, serial):
    """GET: authors who follow AUTHOR_SERIAL"""
    author, error = get_owner(request, serial)
    if error:
        return error
    
    return Response({
        "type": "followers",
        "followers": [author_json(a) for a in follows.followers(author.id)],
    })
    
# Follow pages (HTML forms for the follow user stories)
@login_required
@require_POST
def follow_author(request, id):
    """Send a follow request from the logged-in author to author `id`"""
    target = get_object_or_404(Author, id=HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id)
    if target.id != request.user.id:
        follows.request_follow(request.user.id, target.id)
    return redirect('authorprofile', id=id)

@login_required
@require_POST
def unfollow_author(request, id):
    """Unfollow author `id`, or cancel a pending follow request"""
    target = get_object_or_404(Author, id=HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id)
    follows.unfollow(request.user.id, target.id)
    return redirect('authorprofile', id=id)

@login_required
@require_POST
def unfollow_by_id(request):
    target = request.POST.get('author_id', '').strip().rstrip('/')
    if not is_local(target):
        entry_federation.notify_relationship_removal(target, 'followers', request.user.id)
    follows.unfollow(request.user.id, target)
    return redirect('authorprofile', id=request.user.serial)

def node_label(author_id):
    """Short name for an author's node: Heroku hostnames lose the random suffix and .herokuapp.com"""
    host = urlsplit(author_id).hostname or author_id
    if host.endswith(".herokuapp.com"):
        host = host[:-len(".herokuapp.com")]
        host = re.sub(r"-[0-9a-f]{12}$", "", host)
    return host

def authors_for_display(author_ids):
    """
    Name and profile link for each author id, local or remote
    authors we don't have stored are still listed, but by their id.
    """
    names = dict(Author.objects.filter(id__in=author_ids).values_list("id", "display_name"))
    return [
        {
            "id": author_id,
            "name": names.get(author_id, author_id),
            "serial": serial_from_fqid(author_id) if is_local(author_id) else None,
            "node": None if is_local(author_id) else node_label(author_id),
            "host": None if is_local(author_id) else urlsplit(author_id).hostname,
        }
        for author_id in author_ids
    ]

@login_required
def follow_requests_page(request):
    """List the logged-in author's pending follow requests, local or remote"""
    pending = follows.pending_request(request.user.id)
    requesters = authors_for_display(list(pending.values_list("follower", flat=True)))
    return render(request, 'follow_requests.html', {'requesters': requesters})

@login_required
@require_POST
def approve_follower(request):
    """Approve the follow request from author whose full id is posted as follower_id"""
    follows.accept_follower(request.user.id, request.POST.get("follower_id", ""))
    return redirect('follow_requests_page')

@login_required
@require_POST
def deny_follower(request):
    """Deny the follow request from author whose full id is posted as follower_id"""
    follower_id = request.POST.get('follower_id', '')
    if not is_local(follower_id):
        entry_federation.notify_relationship_removal(follower_id, 'following', request.user.id)
    follows.remove_follower(request.user.id, follower_id)
    return redirect('follow_requests_page')

# Entry Views
def get_requester_and_admin(request):
    """Return (requester, is_admin) for the current request: requester is the
    logged-in Author or None, and is_admin is True for staff/superusers."""
    requester = request.user if request.user.is_authenticated else None
    is_admin = request.user.is_authenticated and (request.user.is_staff or request.user.is_superuser)
    return requester, is_admin

def stream_queryset(request):
    requester, is_admin = get_requester_and_admin(request)
    return visible_to(Entry.objects.all(), requester, is_admin = False)

@api_view(['GET'])
def stream_api(request):
    return entries_response(paginate_entries(stream_queryset(request), request), request)

@api_view(['GET'])
def stream_page(request):
    page_obj = decorate_for_template(paginate_entries(stream_queryset(request), request))
    return render(request, 'stream.html', {'page_obj': page_obj})

@api_view(['GET'])
def browse_page(request):
    public_entries = available_copies(Entry.objects.filter(visibility=VisibilityType.PUBLIC))
    page_obj = decorate_for_template(paginate_entries(public_entries, request))
    return render(request, 'browse.html', {'page_obj': page_obj})

DEFAULT_PAGE_SIZE = 10
MAX_PAGE_SIZE = 100

def parse_page_size(request):
    raw = request.GET.get('size',DEFAULT_PAGE_SIZE)
    try:
        psize = int(raw)
    except ValueError:
        psize = DEFAULT_PAGE_SIZE
    
    if psize < 1:
        psize = DEFAULT_PAGE_SIZE
    return min(psize, MAX_PAGE_SIZE)

def paginate_entries(queryset, request):
    ordered = queryset.order_by("-published")
    paginator = Paginator(ordered, parse_page_size(request))
    return paginator.get_page(request.GET.get("page", 1))

def entries_response(page_obj, request):
    return Response({'entries': EntryReadSerializer(page_obj.object_list, many=True,
                                                    context={'request': request}).data})

def decorate_for_template(page_obj):
    author_ids = set(e.author for e in page_obj.object_list)
    author_names = Author.objects.filter(id__in=author_ids)
    auth_map = {a.id: a.display_name for a in author_names}
    
    for entry in page_obj.object_list:
        entry.author_serial = serial_from_fqid(entry.author)
        entry.entry_serial = serial_from_fqid(entry.id)
        entry.author_display_name = auth_map.get(entry.author, "Unknown Author")
       
        # entries pushed from other nodes open by full ID and have no local profile page
        entry.is_local = is_local(entry.id)


    return page_obj

def entry_detail(request, author_serial, entry_serial):
    """Return a single entry as JSON if the requester is allowed to view it,
    otherwise 404."""
    entry_id = rebuild_fqid(author_serial, entry_serial)
    entry = get_object_or_404(Entry, pk=entry_id)

    requester, is_admin = get_requester_and_admin(request)
    if not can_view_entry(requester, entry, is_admin):
        return Response(status=status.HTTP_404_NOT_FOUND)

    return Response(EntryReadSerializer(entry, context={'request': request}).data)

@api_view(['GET'])
def entry_detail_by_fqid(request, entry_fqid):
    """GET [local]: return the entry whose full URL ID is ENTRY_FQID (percent-encoded
    in the path), using the same visibility rules as /api/authors/{A}/entries/{E}.
    Missing and hidden entries get the same 404 so existence isn't revealed."""
    entry = Entry.objects.filter(pk=normalize_fqid(entry_fqid)).first()

    requester, is_admin = get_requester_and_admin(request)
    if entry is None or not can_view_entry(requester, entry, is_admin):
        return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)

    return Response(EntryReadSerializer(entry, context={'request': request}).data)

def entry_list(request, author_serial):
    """Return a paginated, visibility-filtered list of a given author's
    entries, scoped to what the requester is allowed to see."""
    author_id = rebuild_author_fqid(author_serial)
    author = get_object_or_404(Author, id=author_id)
    requester, is_admin = get_requester_and_admin(request)

    queryset = Entry.objects.filter(author=author.id)
    queryset = visible_to(queryset, requester, is_admin)
    queryset = queryset.order_by('-published')

    paginator = Paginator(queryset, int(request.GET.get("size", 10)))
    page_obj = paginator.get_page(request.GET.get("page", 1))

    return entries_response(page_obj, request)


@api_view(['GET'])
def entry_browse(request):
    """Return a paginated, node-wide feed of public entries, visible to
    anyone regardless of authentication."""
    requester, is_admin = get_requester_and_admin(request)

    queryset = available_copies(Entry.objects.exclude(visibility=VisibilityType.DELETED))
    queryset = queryset.filter(visibility=VisibilityType.PUBLIC)
    queryset = queryset.order_by('-published')

    return entries_response(paginate_entries(queryset, request), request)


def entry_detail_page(request, id, entry_id):
    """Render a single entry's HTML page if the requester is allowed to view it, otherwise 404"""
    entry = get_object_or_404(Entry, pk=rebuild_fqid(id, entry_id))
    return render_entry_page(request, entry)


def entry_detail_page_by_fqid(request, entry_fqid):
    """HTML page for an entry by its full ID, so entries other nodes pushed to us can be opened"""
    entry = get_object_or_404(Entry, pk=normalize_fqid(entry_fqid))
    return render_entry_page(request, entry)


def render_entry_page(request, entry):
    """Render entrydetail.html for entry, or 404 if the requester can't see it"""
    requester, is_admin = get_requester_and_admin(request)
    if not can_view_entry(requester, entry, is_admin):
        raise Http404("Entry not found.")

    entry.author_serial = entry.author.rstrip("/").split("/")[-1]
    entry.entry_serial = entry.id.rstrip("/").split("/")[-1]
    is_owner = requester is not None and requester.id == entry.author

    likes_count = Like.objects.filter(object=entry.id).count()

    author = Author.objects.filter(id=entry.author).first()

    return render(request, 'entrydetail.html', {
        'entry': entry,
        'is_owner': is_owner,
        'author_display_name': author.display_name if author else "Unknown Author",
        'likes_count': likes_count,
    })


def entry_list_page(request, id):
    """Render a paginated, visibility-filtered HTML page of an author's entries"""
    author_id = rebuild_author_fqid(id)
    author = get_object_or_404(Author, id=author_id)

    requester, is_admin = get_requester_and_admin(request)

    queryset = Entry.objects.filter(author=author.id)
    queryset = visible_to(queryset, requester, is_admin)
    queryset = queryset.order_by('-published')

    paginator = Paginator(queryset, int(request.GET.get("size", 10)))
    page_obj = paginator.get_page(request.GET.get("page", 1))

    for entry in page_obj:
        entry.author_serial = entry.author.rstrip("/").split("/")[-1]
        entry.entry_serial = entry.id.rstrip("/").split("/")[-1]

    return render(request, 'entrylist.html', {
        "author": author,
        "is_owner": requester is not None and requester.id == author.id,
        "page_obj": page_obj,
    })

def image_response(request, entry):
    """Raw image bytes for an image entry the requester may view; the same 404 for
    missing, hidden, or non-image entries, so existence isn't revealed."""
    requester, is_admin = get_requester_and_admin(request)
    if entry is None or not can_view_entry(requester, entry, is_admin):
        return Response(status=status.HTTP_404_NOT_FOUND)

    if entry.contentType not in [ContentType.PNG, ContentType.JPEG]:
        return Response(status=status.HTTP_404_NOT_FOUND)

    raw_bytes = base64.b64decode(entry.content)
    content_type = "image/png" if entry.contentType == ContentType.PNG else "image/jpeg"

    return HttpResponse(raw_bytes, content_type=content_type)

@api_view(['GET'])
def entry_image(request, author_serial, entry_serial):
    """GET /api/authors/{AUTHOR_SERIAL}/entries/{ENTRY_SERIAL}/image (local images)"""
    entry = Entry.objects.filter(pk=rebuild_fqid(author_serial, entry_serial)).first()
    return image_response(request, entry)

@api_view(['GET'])
def entry_image_by_fqid(request, entry_fqid):
    """GET /api/entries/{ENTRY_FQID}/image: finds the image by full ID, so it also
    serves images other nodes pushed to us"""
    entry = Entry.objects.filter(pk=normalize_fqid(entry_fqid)).first()
    return image_response(request, entry)


@api_view(['GET', 'PUT', 'DELETE'])
def entry_detail_dispatch(request, author_serial, entry_serial):
    if request.method == 'GET':
        return entry_detail(request, author_serial, entry_serial)
    return api_updateentry(request, author_serial, entry_serial)


@api_view(['GET', 'POST'])
def entry_list_dispatch(request, author_serial):
    if request.method == 'GET':
        return entry_list(request, author_serial)
    return api_returnentries(request, author_serial)   

# Process the form
def createentry(request, id):
    # find the author whose profile we're creating an entry under
    author = get_object_or_404(Author, id=HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id)

    # only the logged in author can create entries on their account
    if not request.user.is_authenticated:
        return redirect('login')

    if request.user.id != author.id:
        return HttpResponseForbidden("You cannot create entries for another author.")

    if request.method == 'POST':
        # get the form data
        data = request.POST.copy()

        # check whether the user uploaded an image
        image = request.FILES.get('image')

        # process an uploaded image
        if image:
            if image.content_type not in ('image/png', 'image/jpeg'):
                return render(request, 'createentry.html', {
                    'errors': {'image': 'Only PNG and JPEG images are supported.'}
                })

            # convert the uploaded image into base64 text. Binary image data represented as text
            data['content'] = base64.b64encode(image.read()).decode('ascii')
            data['contentType'] = image.content_type + ';base64'

        # validate the submitted form data using the existing serializer
        serializer = EntryWriteSerializer(data=data)

        # save entry data
        if serializer.is_valid():
            entry = serializer.save(author=request.user.id)

            # send the new entry to remote followers/friends once it's saved
            deliver_entry(entry)

            return redirect('authorprofile', id=id)

        return render(request, 'createentry.html', {
            'errors': serializer.errors
        })

    # GET requests display the empty form
    return render(request, 'createentry.html')

def editentry(request, id, entry_id):
    # find the entry using its full URL ID in the database
    author_id = HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id
    entry_fqid = author_id + "/entries/" + entry_id
    entry = get_object_or_404(Entry, id=entry_fqid)

    # only the entry's owner can edit it
    if not request.user.is_authenticated:
        return redirect('login')

    if request.user.id != entry.author:
        return HttpResponseForbidden("You cannot edit another author's entry.")

    # deleted entries cannot be edited
    if entry.visibility == "DELETED":
        raise Http404("Entry not found.")

    # check if the existing entry is a PNG or JPEG image
    is_image = entry.contentType in ("image/png;base64", "image/jpeg;base64")

    if request.method == 'POST':
        # make a copy of the form data so we can modify it
        data = request.POST.copy()

        if is_image:
            # check if the user uploaded a replacement image
            image = request.FILES.get('image')

            if image:
                # reject files that are not PNG or JPEG
                if image.content_type not in ("image/png", "image/jpeg"):
                    return render(request, 'editentry.html', {
                        'entry': entry,
                        'is_image': is_image,
                        'errors': {'image': ['Only PNG and JPEG images are supported.']}
                    })

                # convert the replacement image to Base64
                data['content'] = base64.b64encode(image.read()).decode('ascii')

                # save the new image's content type
                data['contentType'] = image.content_type + ';base64'

            else:
                # keep the original image if no replacement was uploaded
                data['content'] = entry.content
                data['contentType'] = entry.contentType

        # validate the edited data using our existing serializer
        serializer = EntryWriteSerializer(entry, data=data)

        # save the updated entry if the data is valid
        if serializer.is_valid():
            entry = serializer.save(updated=timezone.now())

            # send the edited entry to remote nodes
            # calls federation after a browser edit
            sync_edited_entry(entry)

            return redirect('authorprofile', id=id)

        # redisplay the form with validation errors if the data is invalid
        return render(request, 'editentry.html', {
            'entry': entry,
            'is_image': is_image,
            'errors': serializer.errors
        })

    # GET requests display the form with the entry's existing data
    return render(request, 'editentry.html', {
        'entry': entry,
        'is_image': is_image
    })


def deleteentry(request, id, entry_id):
    # find the entry using its full URL ID
    author_id = HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id
    entry_fqid = author_id + "/entries/" + entry_id

    entry = get_object_or_404(Entry, id=entry_fqid)

    # only the logged in owner can delete the entry
    if not request.user.is_authenticated:
        return redirect('login')

    if request.user.id != entry.author:
        return HttpResponseForbidden("You cannot delete another author's entry.")

    if entry.visibility == "DELETED":
        raise Http404("Entry not found.")

    # delete only when the form sends a POST request
    if request.method == 'POST':
        # soft delete
        entry.visibility = "DELETED"
        entry.save()

        # notify remote nodes that the entry was deleted
        # triggers federation after a browser delete
        sync_edited_entry(entry)
        
        return redirect('authorprofile', id=id)

    # reject other http methods
    return HttpResponseNotAllowed(['POST'])

  
@staff_member_required
@permission_required('social.change_author', raise_exception=True)
@require_http_methods(['GET', 'POST'])
def admin_verify_users(req):
    if req.method == 'POST':
        author = get_object_or_404(Author, pk=req.POST.get('author_id', ''))
        author.is_active = True
        author.save(update_fields=['is_active'])
        messages.success(req, f'{author.display_name} has been activated.')
        return redirect('admin_verify_users')

    inactive = Author.objects.filter(is_active=False).order_by('date_joined')
    return render(req, 'admin/quick_verify.html', {'inactive_authors': inactive})


def _collection_entry(request, entry_id):
    entry = get_object_or_404(Entry, pk=entry_id)
    requester, is_admin = get_requester_and_admin(request)
    if entry.visibility == VisibilityType.DELETED or not can_view_entry(requester, entry, is_admin):
        raise Http404('Entry not found.')
    return entry


def _collection_response(request, kind, target_id, web):
    from rest_framework.exceptions import ValidationError
    from .entry_collections import COMMENT_PAGE_SIZE, LIKE_PAGE_SIZE, collection_page, likes_for
    from .models import Comment
    from .serializers import CommentsSerializer, LikesSerializer

    default_size = COMMENT_PAGE_SIZE if kind == 'comments' else LIKE_PAGE_SIZE
    try:
        page = int(request.GET.get('page', 1))
        size = int(request.GET.get('size', default_size))
    except (TypeError, ValueError):
        raise ValidationError('Page and size must be positive integers.')
    if page < 1 or size < 1:
        raise ValidationError('Page and size must be positive integers.')
    queryset = Comment.objects.filter(entry=target_id) if kind == 'comments' else likes_for(target_id)
    data = collection_page(queryset, kind, target_id, web, page_number=page, size=min(size, MAX_PAGE_SIZE))
    serializer = CommentsSerializer if kind == 'comments' else LikesSerializer
    return Response(serializer(data, context={'request': request}).data)


@api_view(['GET'])
def entry_comments(request, author_serial, entry_serial):
    from .entry_collections import web_url
    entry = _collection_entry(request, rebuild_fqid(author_serial, entry_serial))
    return _collection_response(request, 'comments', entry.id, web_url(entry.id))


@api_view(['GET'])
def entry_likes(request, author_serial, entry_serial):
    from .entry_collections import web_url
    entry = _collection_entry(request, rebuild_fqid(author_serial, entry_serial))
    return _collection_response(request, 'likes', entry.id, web_url(entry.id))


@api_view(['GET'])
def comment_likes(request, author_serial, comment_serial):
    from .entry_collections import web_url
    from .models import Comment
    comment_id = rebuild_author_fqid(author_serial).rstrip('/') + '/commented/' + comment_serial
    comment = get_object_or_404(Comment, pk=comment_id)
    entry = _collection_entry(request, comment.entry)
    return _collection_response(request, 'likes', comment.id, web_url(entry.id))
# Likes
@login_required
def like_entry_page(request, id=None, entry_id=None, entry_fqid=None):
    if request.method != "POST":
        return HttpResponse("Invalid request", status=400)

    entry_fqid = normalize_fqid(entry_fqid) if entry_fqid else rebuild_fqid(id, entry_id)

    try:
        like, created = likes.like_entry(
            request.user.id,
            entry_fqid
        )
    except Entry.DoesNotExist as e:
        return HttpResponse(str(e), status=404)
    except ValueError as e:
        return HttpResponse(str(e), status=400)

    return redirect(
        'entry_detail_page_fqid',
        entry_fqid=entry_fqid
    )

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def entry_likes_legacy(request, id, entry_serial):
    """Get all likes on an entry."""
    entry_fqid = rebuild_fqid(id, entry_serial)

    try:
        all_likes = likes.get_likes(request.user.id, entry_fqid)
    except ValueError as e:
        return Response(
            {"detail": str(e)},
            status=status.HTTP_404_NOT_FOUND
        )

    serializer = LikeSerializer(all_likes, many=True)

    return Response({
        "type": "likes",
        "id": request.build_absolute_uri(),
        "page_number": 1,
        "size": 50,
        "count": all_likes.count(),
        "src": serializer.data[:50]
    }, status=status.HTTP_200_OK)
