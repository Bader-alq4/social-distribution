from django.urls import path
from . import views

urlpatterns = [

    path('', views.index, name='index'),
    path('authors/<str:id>/', views.authorprofile, name='authorprofile'),
    path('api/authors/<str:id>/', views.api_authorprofile, name='api_authorprofile'),
    path('api/authors/<str:id>/entries/', views.api_returnentries, name='api_returnentries'),
    path('authors/<str:id>/edit/', views.editprofile, name='editprofile'),
    path('api/authors/<str:id>/edit/', views.api_editprofile, name='api_editprofile'),
    path('api/authors/<str:id>/entries/<str:entry_id>', views.api_updateentry, name='api_updateentry'),

]