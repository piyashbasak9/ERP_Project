import io
from unittest.mock import patch

from botocore.exceptions import ClientError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings


class VerifyStorageCommandTests(SimpleTestCase):
    class MemoryStorage:
        def __init__(self):
            self.objects = {}

        def save(self, name, content):
            self.objects[name] = content.read()
            return name

        def open(self, name, _mode):
            return io.BytesIO(self.objects[name])

        def delete(self, name):
            self.objects.pop(name, None)

        def exists(self, name):
            return name in self.objects

    class PrivateBucketClient:
        def list_objects_v2(self, **_kwargs):
            raise ClientError(
                {
                    'Error': {'Code': 'AccessDenied'},
                    'ResponseMetadata': {'HTTPStatusCode': 403},
                },
                'ListObjectsV2',
            )

        def get_object(self, **_kwargs):
            raise ClientError(
                {
                    'Error': {'Code': 'AccessDenied'},
                    'ResponseMetadata': {'HTTPStatusCode': 403},
                },
                'GetObject',
            )

    @override_settings(
        AWS_STORAGE_BUCKET_NAME='private-test-bucket',
        AWS_S3_ENDPOINT_URL='https://storage.example.invalid',
        AWS_S3_REGION_NAME='test',
    )
    def test_private_bucket_checks_pass_and_temporary_object_is_removed(self):
        storage = self.MemoryStorage()
        output = io.StringIO()
        with (
            patch(
                'core.branch.management.commands.verify_storage.default_storage',
                storage,
            ),
            patch(
                'core.branch.management.commands.verify_storage.boto3.client',
                return_value=self.PrivateBucketClient(),
            ),
        ):
            call_command('verify_storage', stdout=output)

        lines = output.getvalue().splitlines()
        self.assertEqual(len(lines), 5)
        self.assertTrue(all(line.startswith('PASS: ') for line in lines), lines)
        self.assertEqual(storage.objects, {})
        self.assertNotIn('verify-storage/', output.getvalue())

    @override_settings(
        AWS_STORAGE_BUCKET_NAME='private-test-bucket',
        AWS_S3_ENDPOINT_URL='https://storage.example.invalid',
        AWS_S3_REGION_NAME='test',
    )
    def test_publicly_readable_bucket_fails_without_leaking_object_name(self):
        storage = self.MemoryStorage()
        output = io.StringIO()
        public_client = type(
            'PublicBucketClient',
            (),
            {
                'list_objects_v2': lambda self, **_kwargs: {'Contents': []},
                'get_object': lambda self, **_kwargs: {'Body': io.BytesIO(b'public')},
            },
        )()
        with (
            patch(
                'core.branch.management.commands.verify_storage.default_storage',
                storage,
            ),
            patch(
                'core.branch.management.commands.verify_storage.boto3.client',
                return_value=public_client,
            ),
            self.assertRaisesRegex(CommandError, 'checks failed'),
        ):
            call_command('verify_storage', stdout=output)

        self.assertIn('FAIL: Anonymous bucket listing denied', output.getvalue())
        self.assertIn('FAIL: Object has no public access URL', output.getvalue())
        self.assertNotIn('verify-storage/', output.getvalue())
        self.assertEqual(storage.objects, {})
