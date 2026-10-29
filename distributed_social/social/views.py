import base64
from django.http import Http404, HttpResponse, JsonResponse
from django.core.paginator import Paginator
from .models import Entry, Following, VisibilityType, ContentType
from .serializers import EntryReadSerializer
from .utils import rebuild_fqid, rebuild_author_fqid
from .visibility import visible_to, can_view_entry

# Function to get the requester and admin from the request
def get_requester_and_admin(request):
    # Checks if user is logged in and sets requester to user if so, else None
    requester = request.user if request.user.is_authenticated else None
    # Checks if user is admin (staff or superuser) and sets is_admin to True if so, else False
    is_admin = request.user.is_authenticated and (request.user.is_staff or request.user.is_superuser)
    return requester, is_admin

# Function that returns the full entry if the requester can view it
def entry_detail(request, author_serial, entry_serial):
    # Rebuilds the entry ID from the author and entry serial
    entry_id = rebuild_fqid(author_serial, entry_serial)
    # Fetches the entry from the database
    entry = Entry.objects.filter(pk=entry_id).first()
    # Checks if the entry exists
    if entry is None:
        raise Http404("Does Not Exist")

    # Gets the requester and admin
    requester, is_admin = get_requester_and_admin(request)

    # Checks if the requester can view the entry
    if not can_view_entry(requester, entry, is_admin):
        raise Http404("Does Not Exist")

    # Returns the entry as a JSON response
    return JsonResponse(EntryReadSerializer(entry).data)

# Function that returns a list of entries for a specific author if the requester can view them
def entry_list(request, author_serial):
    # Rebuilds the author ID from the author serial
    author_id = rebuild_author_fqid(author_serial)
    # Gets the requester and admin
    requester, is_admin = get_requester_and_admin(request)

    # Filters entries by author ID
    queryset = Entry.objects.filter(author=author_id)
    # Filters entries by visibility
    queryset = visible_to(queryset, requester, is_admin)
    # Orders entries by publication date
    queryset = queryset.order_by('-published')

    # Returns entries in pages
    paginator = Paginator(queryset, int(request.GET.get("size", 10)))
    page_obj = paginator.get_page(request.GET.get("page", 1))

    # Returns the entries as a JSON response
    return JsonResponse({"entries": [EntryReadSerializer(entry).data for entry in page_obj]})


# Function that returns a list of public entries that the requester can view
def entry_browse(request):
    # Gets the requester and admin
    requester, is_admin = get_requester_and_admin(request)

    # Excludes deleted entries
    queryset = Entry.objects.exclude(visibility=VisibilityType.DELETED)
    # Filters for public entries
    queryset = queryset.filter(visibility=VisibilityType.PUBLIC)
    # Orders entries by publication date
    queryset = queryset.order_by('-published')

    # Returns entries in pages
    paginator = Paginator(queryset, int(request.GET.get("size", 10)))
    page_obj = paginator.get_page(request.GET.get("page", 1))

    # Returns the entries as a JSON response
    return JsonResponse({"entries": [EntryReadSerializer(entry).data for entry in page_obj]})

# Function that returns the image of an entry if the requester can view it
def entry_image(request, author_serial, entry_serial):
    # Rebuilds the entry ID from the author and entry serial
    entry_id = rebuild_fqid(author_serial, entry_serial)
    # Fetches the entry from the database
    entry = Entry.objects.filter(pk=entry_id).first()
    # Checks if the entry exists
    if entry is None:
        raise Http404("Does Not Exist")

    # Gets the requester and admin
    requester, is_admin = get_requester_and_admin(request)
    # Checks if the requester can view the entry
    if not can_view_entry(requester, entry, is_admin):
        raise Http404("Does Not Exist")

    # Checks if the entry is an image
    if entry.contentType not in [ContentType.PNG, ContentType.JPEG]:
        raise Http404("Does Not Exist")

    # Decodes the entry content
    raw_bytes = base64.b64decode(entry.content)
    # Sets the content type
    content_type = "image/png" if entry.contentType == ContentType.PNG else "image/jpeg"

    # Returns the image
    return HttpResponse(raw_bytes, content_type=content_type)