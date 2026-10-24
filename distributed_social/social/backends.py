"""
Copyright (c) 2026 All Rights Reserved.
Authors: Aidan Undheim,
"""

from django.contrib.auth.backends import ModelBackend


class ConfirmedAuthorBackend(ModelBackend):
    """Users must be confirmed to be able to log in - we use user.is_active for this"""

    def user_can_authenticate(self, user):
        return super().user_can_authenticate(user)
