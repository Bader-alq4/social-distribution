from django.contrib.auth.forms import UserCreationForm

from .models import Author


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
