from collections.abc import Mapping

from django.core.exceptions import ImproperlyConfigured

S3_ENVIRONMENT_VARIABLES = (
    'S3_ENDPOINT_URL',
    'S3_BUCKET_NAME',
    'S3_ACCESS_KEY_ID',
    'S3_SECRET_ACCESS_KEY',
    'S3_REGION',
)
PRIVATE_S3_URL_EXPIRE_SECONDS = 300


def private_s3_environment(environ: Mapping[str, str], *, production: bool):
    values = {
        name: environ.get(name, '').strip()
        for name in S3_ENVIRONMENT_VARIABLES
    }
    if not production:
        return None

    missing = [name for name, value in values.items() if not value]
    if missing:
        raise ImproperlyConfigured(
            'Production private object storage requires: '
            + ', '.join(missing)
            + '.'
        )
    return values
