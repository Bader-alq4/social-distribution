from django.shortcuts import get_object_or_404, redirect, render
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from .models import Author, Entry, HOST_PREFIX, API_PREFIX, AUTHORS_PREFIX
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from .serializers import AuthorSerializer, EntrySerializer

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

@api_view(['GET'])
def api_returnentries(request, id):
    author = get_object_or_404(Author, id=HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + id)
    entries = Entry.objects.filter(author=author.id,visibility="PUBLIC").order_by('-published')
    serializer = EntrySerializer(entries, many=True)
    return Response(serializer.data)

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
