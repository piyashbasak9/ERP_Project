"""Django settings for ERP project."""

import os
from datetime import timedelta
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from core.common.storage_config import (
    PRIVATE_S3_URL_EXPIRE_SECONDS,
    private_s3_environment,
)

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
DEBUG = os.environ.get("DJANGO_DEBUG", "0") == "1"
REDIS_URL = os.environ.get("REDIS_URL")
LOCAL_SETTINGS_PATH = BASE_DIR / "ERP" / "local_settings.py"
MFA_ENFORCEMENT_MODE = os.environ.get(
    'MFA_ENFORCEMENT_MODE',
    'disabled' if os.environ.get('DJANGO_ENV', 'local') != 'production' else '',
).strip().lower()
MFA_ENFORCEMENT_ENABLED = MFA_ENFORCEMENT_MODE == 'all'
MFA_ISSUER = os.environ.get('MFA_ISSUER', 'ERP Management System').strip()
MFA_TOTP_VALID_WINDOW = int(os.environ.get('MFA_TOTP_VALID_WINDOW', '1'))

def resolve_database_ssl_options(debug, requested_mode=None, ca_path=None):
    ca_path = (ca_path or "").strip()
    sslmode = (requested_mode or ("prefer" if debug else "require")).strip().lower()
    if not debug and sslmode not in {"require", "verify-ca", "verify-full"}:
        raise ImproperlyConfigured("Production PostgreSQL connections must require TLS.")
    if ca_path:
        sslmode = "verify-full"
    options = {"sslmode": sslmode}
    if ca_path:
        options["sslrootcert"] = ca_path
    return options


DB_SSL_OPTIONS = resolve_database_ssl_options(
    DEBUG or LOCAL_SETTINGS_PATH.is_file(),
    os.environ.get("DB_SSLMODE"),
    os.environ.get("DB_SSL_CA_PATH"),
)

CACHES = {
    "default": (
        {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
        }
        if REDIS_URL
        else {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "erp-local-cache",
        }
    )
}

EMAIL_HOST = os.environ.get("EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "25"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "0") == "1"
EMAIL_USE_SSL = os.environ.get("EMAIL_USE_SSL", "0") == "1"
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "noreply@example.invalid")

ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get(
        "DJANGO_ALLOWED_HOSTS",
        "localhost,127.0.0.1,[::1],erp-project-qkti.onrender.com"
    ).split(",")
    if host.strip()
]

CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000").split(",")
    if origin.strip()
]

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'axes',
    'core.accounts',
    'core.branch',
    'core.audit',
    'core.accounting',
    'core.savings',
    'core.loans',
    'core.collections',
    'core.configuration',
    'core.notifications',
    'core.bulk_imports',
    'core.business',
]

MIDDLEWARE = [
    'core.common.structured_logging.RequestIDMiddleware',
    'core.common.errors.DevelopmentErrorLoggingMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'core.common.middleware.ContentSecurityPolicyMiddleware',
    'core.common.middleware.PagePerformanceMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'core.accounts.middleware.AbsoluteSessionExpiryMiddleware',
    'core.configuration.middleware.UserConfigurationMiddleware',
    'core.branch.middleware.BranchContextMiddleware',
    'core.audit.middleware.AuditContextMiddleware',
    'axes.middleware.AxesMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'core.accounts.global_auth_middleware.GlobalLoginRequiredMiddleware',
    'core.accounts.middleware.URLPermissionMiddleware',
]

ROOT_URLCONF = 'ERP.urls'
X_FRAME_OPTIONS = 'DENY'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.template.context_processors.csrf',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'core.branch.context_processors.branch_context',
                'core.configuration.context_processors.organization_context',
                'core.notifications.context_processors.notification_context',
                'core.common.context_processors.workspace_context',
            ],
            'libraries': {
                'user_formatting': 'core.common.templatetags.user_formatting',
            },
        },
    },
]

WSGI_APPLICATION = 'ERP.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.environ['DB_NAME'],
        'USER': os.environ['DB_USER'],
        'PASSWORD': os.environ['DB_PASSWORD'],
        'HOST': os.environ.get('DB_HOST', 'localhost'),
        'PORT': os.environ.get('DB_PORT', '5432'),
        'CONN_MAX_AGE': 60,
        'ATOMIC_REQUESTS': True,
        'DISABLE_SERVER_SIDE_CURSORS': os.environ.get(
            'DISABLE_SERVER_SIDE_CURSORS',
            'False',
        ).lower() in {'1', 'true', 'yes'},
        'OPTIONS': DB_SSL_OPTIONS,
    }
}

AUTH_USER_MODEL = 'accounts.CustomUser'

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'core.configuration.validators.ConfiguredMinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.Argon2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2PasswordHasher',
]

PASSWORD_RESET_TIMEOUT = 60 * 60

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedStaticFilesStorage',
    },
}

DJANGO_ENV = os.environ.get('DJANGO_ENV', 'local').strip().lower()
S3_ENVIRONMENT = private_s3_environment(
    os.environ,
    production=DJANGO_ENV == 'production',
)

if S3_ENVIRONMENT is not None:
    STORAGES['default'] = {
        'BACKEND': 'storages.backends.s3.S3Storage',
    }
    AWS_S3_ENDPOINT_URL = S3_ENVIRONMENT['S3_ENDPOINT_URL']
    AWS_STORAGE_BUCKET_NAME = S3_ENVIRONMENT['S3_BUCKET_NAME']
    AWS_ACCESS_KEY_ID = S3_ENVIRONMENT['S3_ACCESS_KEY_ID']
    AWS_SECRET_ACCESS_KEY = S3_ENVIRONMENT['S3_SECRET_ACCESS_KEY']
    AWS_S3_REGION_NAME = S3_ENVIRONMENT['S3_REGION']
    AWS_DEFAULT_ACL = 'private'
    AWS_QUERYSTRING_AUTH = True
    AWS_QUERYSTRING_EXPIRE = PRIVATE_S3_URL_EXPIRE_SECONDS
    AWS_S3_FILE_OVERWRITE = False
    AWS_S3_SIGNATURE_VERSION = 's3v4'

MEDIA_URL = '/private-media/'
MEDIA_ROOT = Path(os.environ.get('PRIVATE_MEDIA_ROOT', str(BASE_DIR / 'private_media')))
MAX_UPLOAD_MB = int(os.environ.get('MAX_UPLOAD_MB', '2'))

LOGIN_URL = '/accounts/login/'
LOGIN_REDIRECT_URL = '/'
LOGOUT_REDIRECT_URL = '/accounts/login/'

EXEMPT_FROM_LOGIN = [
    '/static/',
]

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

SECURE_SSL_REDIRECT = not DEBUG
if os.environ.get('SECURE_PROXY_SSL', '0') == '1':
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SECURE_HSTS_SECONDS = 31536000 if not DEBUG else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = not DEBUG
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_AGE = int(os.environ.get('SESSION_IDLE_MINUTES', '30')) * 60
SESSION_SAVE_EVERY_REQUEST = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_ABSOLUTE_TIMEOUT_HOURS = int(os.environ.get('SESSION_ABSOLUTE_TIMEOUT_HOURS', '12'))
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'same-origin'

AUTHENTICATION_BACKENDS = [
    'axes.backends.AxesStandaloneBackend',
    'django.contrib.auth.backends.ModelBackend',
]

AXES_FAILURE_LIMIT = int(os.environ.get('AXES_FAILURE_LIMIT', '5'))
AXES_COOLOFF_TIME = timedelta(minutes=int(os.environ.get('AXES_COOLOFF_MINUTES', '15')))
AXES_RESET_ON_SUCCESS = True
CELERY_BROKER_URL = os.environ.get('CELERY_BROKER_URL', REDIS_URL or '')
CELERY_RESULT_BACKEND = os.environ.get('CELERY_RESULT_BACKEND', REDIS_URL or '')

from django.contrib.messages import constants as messages

PASSWORD_MIN_LENGTH = 12

MESSAGE_TAGS = {
    messages.DEBUG: 'secondary',
    messages.INFO: 'info',
    messages.SUCCESS: 'success',
    messages.WARNING: 'warning',
    messages.ERROR: 'danger',
}

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'json': {
            '()': 'core.common.structured_logging.SafeJSONFormatter',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'json',
        },
    },
    'loggers': {
        'django': {'handlers': ['console'], 'level': 'INFO', 'propagate': False},
        'ERP': {'handlers': ['console'], 'level': 'INFO', 'propagate': False},
        'core': {'handlers': ['console'], 'level': 'INFO', 'propagate': False},
    },
}

CSRF_FAILURE_VIEW = 'core.common.errors.csrf_failure'

from ERP.local_loader import load_local_settings

load_local_settings(globals())

if not SECRET_KEY:
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY must be configured or supplied by local settings."
    )