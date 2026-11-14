from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters
from .models import Author, Entry, RemoteNode
from .forms import RemoteNodeAdminForm

@admin.register(Author)
class AuthorAdmin(UserAdmin):
    list_display = ("username", "display_name",  "is_staff", "is_active")
    search_fields = ("username", "display_name")

    fieldsets = (
        (None, {"fields": ("username", "password")}),
        ("Profile", {"fields": (
            "display_name", "description", "profile_image", "github",
        )}),
        ("Permissions", {"fields": (
            "is_active", "is_staff", "is_superuser", "groups", "user_permissions",
        )}),
        ("Important dates", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (
        ("Profile", {"fields": (
            "display_name", "description", "profile_image", "github",
        )}),
    )

@admin.register(Entry)
class EntryAdmin(admin.ModelAdmin):
    list_display = ("title", "author", "published", "visibility")
    search_fields = ("title", "author")
    list_filter = ("visibility",)


@admin.register(RemoteNode)
class RemoteNodeAdmin(admin.ModelAdmin):
    form = RemoteNodeAdminForm
    list_display = ('api_base_url', 'inbound_enabled', 'outbound_enabled', 'updated_at')
    list_filter = ('inbound_enabled', 'outbound_enabled')
    search_fields = ('api_base_url', 'inbound_username', 'outbound_username')
    readonly_fields = ('created_at', 'updated_at')
    fields = ('api_base_url', 'outbound_username', 'outbound_password',
              'outbound_enabled', 'inbound_username', 'inbound_password',
              'inbound_enabled', 'created_at', 'updated_at')

    @method_decorator(sensitive_post_parameters('outbound_password', 'inbound_password'))
    def changeform_view(self, request, object_id=None, form_url='', extra_context=None):
        return super().changeform_view(request, object_id, form_url, extra_context)
