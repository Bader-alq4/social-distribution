from django.urls import path
from .views import entry_detail, entry_list, entry_browse, entry_image


urlpatterns = [
    path("authors/<str:author_serial>/entries/<str:entry_serial>", entry_detail),
    path("authors/<str:author_serial>/entries/", entry_list),
    path("authors/<str:author_serial>/entries/<str:entry_serial>/image", entry_image),
    path("entries/", entry_browse), 
]