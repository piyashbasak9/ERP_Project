import pytest
from django.core.exceptions import ImproperlyConfigured

from .storage_config import (
    PRIVATE_S3_URL_EXPIRE_SECONDS,
    private_s3_environment,
)


def test_private_s3_environment_reads_all_production_variables():
    environment = {
        'S3_ENDPOINT_URL': 'configured',
        'S3_BUCKET_NAME': 'configured',
        'S3_ACCESS_KEY_ID': 'configured',
        'S3_SECRET_ACCESS_KEY': 'configured',
        'S3_REGION': 'configured',
    }

    assert private_s3_environment(environment, production=True) == environment


def test_missing_s3_variables_fail_only_in_production():
    assert private_s3_environment({}, production=False) is None

    with pytest.raises(
        ImproperlyConfigured,
        match='S3_ENDPOINT_URL.*S3_BUCKET_NAME.*S3_ACCESS_KEY_ID',
    ):
        private_s3_environment({}, production=True)


def test_private_s3_signed_url_expiry_is_at_most_five_minutes():
    assert 0 < PRIVATE_S3_URL_EXPIRE_SECONDS <= 300
