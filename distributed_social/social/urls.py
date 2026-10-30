from django.urls import path
from django.contrib.auth.views import LoginView, LogoutView
from . import views
from social.views import entry_detail, entry_list, entry_browse, entry_image

urlpatterns = [

    path('', views.index, name='index'),
    path('login/', LoginView.as_view(template_name='login.html'), name='login'),
    path('logout/', LogoutView.as_view(), name='logout'),
    path('authors/<str:id>/', views.authorprofile, name='authorprofile'),
    path('api/authors/<str:id>/', views.api_authorprofile, name='api_authorprofile'),
    path('api/authors/<str:id>/entries/', views.api_returnentries, name='api_returnentries'),
    path('authors/<str:id>/edit/', views.editprofile, name='editprofile'),
    path('api/authors/<str:id>/edit/', views.api_editprofile, name='api_editprofile'),
    path('api/authors/<str:id>/entries/<str:entry_id>', views.api_updateentry, name='api_updateentry'),
    path('api/authors/<str:serial>/following/<path:foreign_fqid>/', views.following_detail, name='following_detail'),
    path('api/authors/<str:serial>/followers/<path:foreign_fqid>/', views.followers_detail, name='follower_detail'),
    path('api/authors/<str:serial>/follow_requests/', views.follow_requests, name='follow_requests'),
    path("authors/<str:author_serial>/entries/<str:entry_serial>", entry_detail),
    path("authors/<str:author_serial>/entries/", entry_list),
    path("authors/<str:author_serial>/entries/<str:entry_serial>/image", entry_image),
    path("entries/", entry_browse), 

]
