"""Encryption for credentials that must be sent to a remote node."""
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


def credential_cipher():
    key = settings.NODE_CREDENTIAL_KEY
    if not key:
        raise ImproperlyConfigured('Set NODE_CREDENTIAL_KEY before storing outbound node passwords.')
    try:
        return Fernet(key)
    except (ValueError, TypeError):
        raise ImproperlyConfigured('NODE_CREDENTIAL_KEY must be a valid Fernet key.') from None


def encrypt_password(password):
    return credential_cipher().encrypt(password.encode('utf-8')).decode('ascii')


def decrypt_password(ciphertext):
    try:
        return credential_cipher().decrypt(ciphertext.encode('ascii')).decode('utf-8')
    except (InvalidToken, UnicodeError):
        raise ImproperlyConfigured('Cannot decrypt node credentials with NODE_CREDENTIAL_KEY.') from None
