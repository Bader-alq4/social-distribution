"""
Copyright (c) 2026 All Rights Reserved.
Authors: Aidan Undheim,
"""

import uuid

from django.contrib.auth.base_user import BaseUserManager


class AuthorManager(BaseUserManager):
    def create_user(self, username, password=None, **extra_fields):
        if not username:
            raise ValueError("A username is required.")
        user = self.model(
            username=self.model.normalize_username(username), **extra_fields,
        )
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_imported_author(self, **profile_fields):
        """Store a public profile using a private, non-login account identity."""
        profile_fields.update(
            username=f'imported_{uuid.uuid4().hex}',
            is_active=False, is_staff=False, is_superuser=False,
        )
        return self.create_user(password=None, **profile_fields)

    def create_superuser(self, username, password=None, **extra_fields):
        for field in ("is_staff", "is_superuser", "is_active"):
            extra_fields.setdefault(field, True)
            if extra_fields[field] is not True:
                raise ValueError(f"Superusers must have {field}=True.")
        return self.create_user(username, password, **extra_fields)
