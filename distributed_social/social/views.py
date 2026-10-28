from django.shortcuts import get_object_or_404, redirect, render
from .models import Author, Entry, HOST_PREFIX, API_PREFIX, AUTHORS_PREFIX
from rest_framework.decorators import api_view
from rest_framework.response import Response
from .serializers import AuthorSerializer, EntrySerializer, EntryWriteSerializer
from rest_framework import status
from django.utils import timezone

# Create your views here.

def index(request):
    authors =  Author.objects.all()
    return render(request, 'index.html', {'authors': authors})

def authorprofile(request, id):
    author = get_object_or_404(Author, id=HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id)
    entries = Entry.objects.filter(author=author.id,visibility="PUBLIC").order_by('-published')
    return render(request, 'authorprofile.html', {'author': author, 'entries': entries})

def editprofile(request, id):
    author = get_object_or_404(Author, id=HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id)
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
def api_editprofile(request, id):
    author = get_object_or_404(Author, id=HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id)
    if request.method =="POST":
        author.display_name = request.POST['display_name']
        author.description = request.POST['description']
        author.profile_image = request.POST['profile_image']
        author.github = request.POST['github']
        author.save()
        return redirect('authorprofile', id=author.serial)
    return render(request, 'editprofile.html', {'author': author})