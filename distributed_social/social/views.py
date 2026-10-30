import base64
from django.shortcuts import get_object_or_404, redirect, render
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from .models import Author, Entry, HOST_PREFIX, API_PREFIX, AUTHORS_PREFIX
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from django.utils import timezone
from .serializers import (
    AuthorSerializer,
    EntrySerializer,
    EntryWriteSerializer,
    FollowingSerializer,
    NestedAuthorField,
    EntryReadSerializer,
)
from . import follows
from django.http import HttpResponse
from django.core.paginator import Paginator
from .models import Entry, Following, VisibilityType, ContentType
from .utils import rebuild_fqid, rebuild_author_fqid
from .visibility import visible_to, can_view_entry

# Create your views here.

def index(request):
    authors =  Author.objects.all()
    return render(request, 'index.html', {'authors': authors})

def authorprofile(request, id):
    author = get_object_or_404(Author, id=HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id)
    entries = Entry.objects.filter(author=author.id,visibility="PUBLIC").order_by('-published')
    return render(request, 'authorprofile.html', {'author': author, 'entries': entries})

@login_required
def editprofile(request, id):
    author = get_object_or_404(Author, id=HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id)
    if request.user.pk != author.pk:
        raise PermissionDenied
    return render(request, 'editprofile.html', {'author': author})
@api_view(['GET'])
def api_authorprofile(request, id):
    author = get_object_or_404(Author, id=HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id)
    serializer = AuthorSerializer(author)
    return Response(serializer.data)

@api_view(['GET', 'POST'])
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

        # the author comes from the logged in account not the request body
        entry = serializer.save(author=request.user.id)

        return Response(EntrySerializer(entry).data, status=status.HTTP_201_CREATED)

    entries = Entry.objects.filter(author=author.id,visibility="PUBLIC").order_by('-published')
    serializer = EntrySerializer(entries, many=True)
    return Response(serializer.data)

@api_view(['PUT', 'DELETE'])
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

    # Soft-delete the entry so it stays in the database.
    if request.method == 'DELETE':
        if entry.visibility == 'DELETED':
            return Response(
                {"detail": "Entry not found."},
                status=status.HTTP_404_NOT_FOUND
            )

        entry.visibility = 'DELETED'
        entry.save()

        return Response(status=status.HTTP_204_NO_CONTENT)

    # validate the new data and update the existing entry
    serializer = EntryWriteSerializer(entry, data=request.data)
    serializer.is_valid(raise_exception=True)

    entry = serializer.save(updated=timezone.now())

    return Response(EntrySerializer(entry).data, status=status.HTTP_200_OK)

@api_view(['POST'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def api_editprofile(request, id):
    author = get_object_or_404(Author, id=HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id)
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

@api_view(["PUT", "DELETE"])
@permission_classes([IsAuthenticated])
def following_detail(request, serial, foreign_fqid):
    """
    PUT: sends a follow request to FOREIGN_AUTHOR_FQID
    DELETE: unfollow FOREIGN_AUTHOR_FQID
    """
    author, error = get_owner(request, serial)
    if error:
        return error
    
    if request.method == "PUT":
        if not Author.objects.filter(id=foreign_fqid).exists():
            return Response({"detail": "No such author."}, status=status.HTTP_404_NOT_FOUND)
        
        try: 
            follow, created = follows.request_follow(author.id, foreign_fqid)
        except ValueError as e:
            return Response({"detail": str(e)},
                            status=status.HTTP_400_BAD_REQUEST)
        code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        return Response(FollowingSerializer(follow).data, status=code)
    
    if follows.unfollow(author.id, foreign_fqid):
        return Response(status=status.HTTP_204_NO_CONTENT)
    return Response(status=status.HTTP_404_NOT_FOUND)

@api_view(["PUT", "DELETE"])
@permission_classes([IsAuthenticated])
def followers_detail(request, serial, foreign_fqid):
    """
    PUT: approve FOREIGN_AUTHOR_FQID's follow request
    DELETE: deny the request, or remove the follower
    """
    author, error = get_owner(request, serial)
    if error:
        return error
    
    if request.method == "PUT":
        if follows.accept_follower(author.id, foreign_fqid):
            return Response(author_json(foreign_fqid))
        return Response(status=status.HTTP_404_NOT_FOUND)
    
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

# Entry Views
def get_requester_and_admin(request):
    """Return (requester, is_admin) for the current request: requester is the
    logged-in Author or None, and is_admin is True for staff/superusers."""
    requester = request.user if request.user.is_authenticated else None
    is_admin = request.user.is_authenticated and (request.user.is_staff or request.user.is_superuser)
    return requester, is_admin


@api_view(['GET'])
def entry_detail(request, author_serial, entry_serial):
    """Return a single entry as JSON if the requester is allowed to view it,
    otherwise 404."""
    entry_id = rebuild_fqid(author_serial, entry_serial)
    entry = get_object_or_404(Entry, pk=entry_id)

    requester, is_admin = get_requester_and_admin(request)
    if not can_view_entry(requester, entry, is_admin):
        return Response(status=status.HTTP_404_NOT_FOUND)

    return Response(EntryReadSerializer(entry).data)


@api_view(['GET'])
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

    return Response({"entries": [EntryReadSerializer(entry).data for entry in page_obj]})


@api_view(['GET'])
def entry_browse(request):
    """Return a paginated, node-wide feed of public entries, visible to
    anyone regardless of authentication."""
    requester, is_admin = get_requester_and_admin(request)

    queryset = Entry.objects.exclude(visibility=VisibilityType.DELETED)
    queryset = queryset.filter(visibility=VisibilityType.PUBLIC)
    queryset = queryset.order_by('-published')

    paginator = Paginator(queryset, int(request.GET.get("size", 10)))
    page_obj = paginator.get_page(request.GET.get("page", 1))

    return Response({"entries": [EntryReadSerializer(entry).data for entry in page_obj]})


@api_view(['GET'])
def entry_image(request, author_serial, entry_serial):
    """Return an entry's raw image bytes if it's an image entry the requester
    is allowed to view, otherwise 404."""
    entry_id = rebuild_fqid(author_serial, entry_serial)
    entry = get_object_or_404(Entry, pk=entry_id)

    requester, is_admin = get_requester_and_admin(request)
    if not can_view_entry(requester, entry, is_admin):
        return Response(status=status.HTTP_404_NOT_FOUND)

    if entry.contentType not in [ContentType.PNG, ContentType.JPEG]:
        return Response(status=status.HTTP_404_NOT_FOUND)

    raw_bytes = base64.b64decode(entry.content)
    content_type = "image/png" if entry.contentType == ContentType.PNG else "image/jpeg"

    return HttpResponse(raw_bytes, content_type=content_type)