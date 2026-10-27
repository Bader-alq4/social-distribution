from distributed_social.social.serializers import EntryReadSerializer
from django.shortcuts import render
from django.http import HttpResponseNotFound
from .models import Entry, Following
from .utils import rebuild_fqid
from .visibility import visible_to, can_view_entry



# Create your views here.
def entry_detail(request, author_serial, entry_serial):
    entry_id = rebuild_fqid(author_serial, entry_serial)

    entry = Entry.objects.filter(pk=entry_id).first()
    if entry is None:
        return HttpResponseNotFound()

    requester = request.user if request.user.is_authenticated else None
    is_admin = request.user.is_authenticated and (request.user.is_staff or request.user.is_superuser)

    if not can_view_entry(requester, entry, is_admin):
        return HttpResponseNotFound()
    
    



    
    