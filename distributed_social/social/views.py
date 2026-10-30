from django.shortcuts import get_object_or_404, redirect, render
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.views.decorators.http import require_http_methods
from .forms import SignUpForm
from django.core.exceptions import PermissionDenied
from .models import Author, Entry, HOST_PREFIX, API_PREFIX, AUTHORS_PREFIX
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from django.utils import timezone
from django.http import HttpResponseForbidden, Http404, HttpResponseNotAllowed 
from .serializers import (
    AuthorSerializer,
    EntrySerializer,
    EntryWriteSerializer,
    FollowingSerializer,
    NestedAuthorField,
)
from . import follows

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
    authors =  Author.objects.all()
    show_admin_link = False
    if request.user.pk is not None:
        pk = request.user.pk
        if Author.objects.get(pk=pk).is_superuser:
            show_admin_link = True
    return render(request, 'index.html', {'authors': authors, 'show_admin_link': show_admin_link})

def authorprofile(request, id):
    author = get_object_or_404(Author, id=HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id)
    entries = Entry.objects.filter(author=author.id,visibility="PUBLIC").order_by('-published')

    # get the serial number from each entry's full URL ID
    for entry in entries:
        entry.serial = entry.id.rstrip("/").split("/")[-1]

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

# Process the form
def createentry(request, id):
    # find the author whose page the user is accessing
    author = get_object_or_404(Author, id=HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id)

    # only the logged in author can create entries on their account
    if not request.user.is_authenticated:
        return redirect('login')

    if request.user.id != author.id:
        return HttpResponseForbidden("You cannot create entries for another author.")

    if request.method == 'POST':
        # validate the submitted form data using the existing serializer
        serializer = EntryWriteSerializer(data=request.POST)

        if serializer.is_valid():
            serializer.save(author=request.user.id)

            return redirect('authorprofile', id=id)

        return render(request, 'createentry.html', {
            'errors': serializer.errors
        })

    # GET requests display the empty form.
    return render(request, 'createentry.html')

def editentry(request, id, entry_id):
    # find the entry using its full URL ID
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

    if request.method == 'POST':
        # validate the edited data using our existing serializer
        serializer = EntryWriteSerializer(entry, data=request.POST)

        if serializer.is_valid():
            serializer.save(updated=timezone.now())
            return redirect('authorprofile', id=id)

        return render(request, 'editentry.html', {
            'entry': entry,
            'errors': serializer.errors
        })

    # GET displays the form with the entry's existing information.
    return render(request, 'editentry.html', {'entry': entry})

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
        return redirect('authorprofile', id=id)

    return HttpResponseNotAllowed(['POST'])

  
@require_http_methods(['GET'])
def admin_verify_users(req):
    inactive = Author.objects.filter(is_active=False).order_by('date_joined')
    print('wtf')
    return render(req, 'admin/quick_verify.html', {'inactive_authors': inactive})