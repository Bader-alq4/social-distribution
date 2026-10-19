"""
Copyright (c) 2026 All Rights Reserved.
Authors: Aidan Undheim,
"""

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

    def create_superuser(self, username, password=None, **extra_fields):
        for field in ("is_staff", "is_superuser", "is_active"):
            extra_fields.setdefault(field, True)
            if extra_fields[field] is not True:
                raise ValueError(f"Superusers must have {field}=True.")
        return self.create_user(username, password, **extra_fields)
