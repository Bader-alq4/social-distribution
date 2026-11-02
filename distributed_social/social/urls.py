from django.urls import path
from django.contrib.auth.views import LoginView, LogoutView
from . import views

urlpatterns = [

    path('', views.index, name='index'),
    path('login/', LoginView.as_view(template_name='login.html'), name='login'),
    path('signup/', views.signup, name='signup'),
    path('logout/', LogoutView.as_view(), name='logout'),
    path('authors/<str:id>/', views.authorprofile, name='authorprofile'),
    path('api/authors/', views.api_authors, name='api_authors'),
    path('api/authors/<str:id>/', views.api_authorprofile, name='api_authorprofile'),
    path('authors/<str:id>/edit/', views.editprofile, name='editprofile'),
    path('api/authors/<str:id>/edit/', views.api_editprofile, name='api_editprofile'),
    
    path('api/authors/<str:serial>/following/<path:foreign_fqid>/', views.following_detail, name='following_detail'),
    path('api/authors/<str:serial>/followers/<path:foreign_fqid>/', views.followers_detail, name='followers_detail'),
    path('api/authors/<str:serial>/follow_requests/', views.follow_requests, name='follow_requests'),
    path('api/authors/<str:serial>/following/', views.following_list, name='following_list'),
    path('api/authors/<str:serial>/followers/', views.followers_list, name='followers_list'),
    path('authors/<str:id>/follow/', views.follow_author, name='follow_author'),
    path('authors/<str:id>/unfollow/', views.unfollow_author, name='unfollow_author'),
    path('follow-requests/', views.follow_requests_page, name='follow_requests_page'),
    path('follow-requests/<str:id>/approve/', views.approve_follower, name='approve_follower'),
    path('follow-requests/<str:id>/deny/', views.deny_follower, name='deny_follower'),

    path("api/stream/", views.stream_api, name="stream_api"),
    path("stream/", views.stream_page, name="stream_page"),
    path("api/authors/<str:author_serial>/entries/<str:entry_serial>/image", views.entry_image, name="entry_image"),
    path("api/entries/", views.entry_browse, name="entry_browse_page"), 
    path("entries/", views.browse_page, name="browse_page"),
    path('authors/<str:id>/entries/new/', views.createentry, name='createentry'),
    path('authors/<str:id>/entries/<str:entry_id>/edit/', views.editentry, name='editentry'),
    path('authors/<str:id>/entries/<str:entry_id>/delete/', views.deleteentry, name='deleteentry'),
    path("api/authors/<str:author_serial>/entries/<str:entry_serial>", views.entry_detail_dispatch, name="entry_detail"),
    path("api/authors/<str:author_serial>/entries/", views.entry_list_dispatch, name="entry_list"),
    path("authors/<str:id>/entries/", views.entry_list_page, name="entry_list_page"),
    path("authors/<str:id>/entries/<str:entry_id>/", views.entry_detail_page, name="entry_detail_page"),
    path("authors/<str:id>/entries/<str:entry_id>/likes/", views.like_entry_page, name="like_entry_page"),
    path("api/authors/<str:id>/entries/<str:entry_serial>/likes/", views.entry_likes, name="entry_likes"),
    path("api/entries/<path:entry_id>/comments/create/", views.create_comment, name="create_comment"),
    path("api/entries/<path:entry_id>/comments/", views.entry_comments, name="entry_comments"),
    path("api/comments/<path:comment_id>/likes/", views.like_comment, name="like_comment"),
    path("authors/<str:id>/entries/<str:entry_id>/comments/", views.comment_section_page, name="comment_section_page"),
    path("authors/<str:id>/entries/<str:entry_id>/comments/create/", views.create_comment_page, name="create_comment_page"),
    path("authors/<str:id>/entries/<str:entry_id>/comments/<path:comment_id>/like/", views.like_comment_page, name="like_comment_page"),
]
