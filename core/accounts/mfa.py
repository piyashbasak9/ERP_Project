import base64
import hashlib

from cryptography.fernet import Fernet
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


def _fernet():
    secret_key = settings.SECRET_KEY
    if not secret_key:
        raise ImproperlyConfigured('DJANGO_SECRET_KEY is required to protect MFA secrets.')
    key = base64.urlsafe_b64encode(
        hashlib.sha256(secret_key.encode('utf-8')).digest()
    )
    return Fernet(key)


def encrypt_totp_secret(secret):
    return _fernet().encrypt(secret.encode('ascii')).decode('ascii')


def decrypt_totp_secret(encrypted_secret):
    return _fernet().decrypt(encrypted_secret.encode('ascii')).decode('ascii')
