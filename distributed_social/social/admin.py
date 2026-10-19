from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import Author

@admin.register(Author)
class AuthorAdmin(UserAdmin):
    list_display = ("username", "display_name",  "is_staff", "is_active")
    search_fields = ("username", "display_name")

    fieldsets = (
        (None, {"fields": ("username", "password")}),
        ("Profile", {"fields": (
            "display_name", "description", "picture_url", "github_url",
        )}),
        ("Permissions", {"fields": (
            "is_active", "is_staff", "is_superuser", "groups", "user_permissions",
        )}),
        ("Important dates", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (
        ("Profile", {"fields": (
            "display_name", "description", "picture_url", "github_url",
        )}),
    )
