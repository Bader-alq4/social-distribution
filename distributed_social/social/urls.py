from django.urls import path
from django.contrib.auth.views import LoginView, LogoutView
from . import views

urlpatterns = [

    path('', views.index, name='index'),
    path('login/', LoginView.as_view(template_name='login.html'), name='login'),
    path('logout/', LogoutView.as_view(), name='logout'),
    path('authors/<str:id>/', views.authorprofile, name='authorprofile'),
    path('api/authors/<str:id>/', views.api_authorprofile, name='api_authorprofile'),
    path('api/authors/<str:id>/entries/', views.api_returnentries, name='api_returnentries'),
    path('authors/<str:id>/edit/', views.editprofile, name='editprofile'),
    path('api/authors/<str:id>/edit/', views.api_editprofile, name='api_editprofile'),

]
