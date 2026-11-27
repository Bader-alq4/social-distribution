from django.contrib.auth.forms import UserCreationForm
from django import forms
from django.core.exceptions import ImproperlyConfigured, ValidationError

from .models import Author, RemoteNode, normalize_node_url


class SignUpForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = Author
        fields = ('username', 'display_name')

    def save(self, commit=True):
        author = super().save(commit=False)
        author.is_active = False
        if commit:
            author.save()
        return author


class RemoteNodeAdminForm(forms.ModelForm):
    outbound_password = forms.CharField(required=False, strip=False,
        widget=forms.PasswordInput(render_value=False),
        help_text='Password accepted by the remote node. Leave blank to keep the current password.')
    inbound_password = forms.CharField(required=False, strip=False,
        widget=forms.PasswordInput(render_value=False),
        help_text='Password this node accepts from the peer. Leave blank to keep the current password.')

    class Meta:
        model = RemoteNode
        fields = ('api_base_url', 'outbound_username', 'outbound_password',
                  'outbound_enabled', 'inbound_username', 'inbound_password', 'inbound_enabled')

    def clean_api_base_url(self):
        return normalize_node_url(self.cleaned_data['api_base_url'])

    def clean(self):
        data = super().clean()
        # Populate private fields before ModelForm runs model validation. Password
        # inputs are never initialized from storage or rendered after a failure.
        for direction in ('outbound', 'inbound'):
            password = data.get(direction + '_password')
            if password:
                try:
                    getattr(self.instance, 'set_' + direction + '_password')(password)
                except (ImproperlyConfigured, ValidationError) as error:
                    self.add_error(direction + '_password', str(error))
        return data
