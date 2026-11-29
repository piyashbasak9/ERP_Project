import uuid

import boto3
from botocore import UNSIGNED
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'Verify private object storage without printing credentials or object keys.'

    def handle(self, *args, **options):
        bucket_name = getattr(settings, 'AWS_STORAGE_BUCKET_NAME', '')
        endpoint_url = getattr(settings, 'AWS_S3_ENDPOINT_URL', '')
        region_name = getattr(settings, 'AWS_S3_REGION_NAME', '')
        if not (bucket_name and endpoint_url and region_name):
            raise CommandError(
                'verify_storage requires configured private S3 storage settings.'
            )

        object_name = f'verify-storage/{uuid.uuid4().hex}.txt'
        payload = b'private storage verification'
        client = boto3.client(
            's3',
            endpoint_url=endpoint_url,
            region_name=region_name,
            config=Config(signature_version=UNSIGNED),
        )
        results = {
            'Upload test object': False,
            'Anonymous bucket listing denied': False,
            'Object has no public access URL': False,
            'Application storage download matches upload': False,
            'Test object deleted': False,
        }
        uploaded = False
        try:
            saved_name = default_storage.save(
                object_name, ContentFile(payload, name='verify.txt')
            )
            uploaded = True
            results['Upload test object'] = saved_name == object_name
            if saved_name != object_name:
                object_name = saved_name

            try:
                client.list_objects_v2(
                    Bucket=bucket_name,
                    Prefix='',
                    MaxKeys=1,
                )
            except ClientError as error:
                status = error.response.get('ResponseMetadata', {}).get(
                    'HTTPStatusCode'
                )
                code = error.response.get('Error', {}).get('Code')
                results['Anonymous bucket listing denied'] = (
                    status in {401, 403}
                    or code in {'AccessDenied', 'AllAccessDisabled'}
                )
            except BotoCoreError:
                pass

            try:
                client.get_object(Bucket=bucket_name, Key=object_name)
            except ClientError as error:
                status = error.response.get('ResponseMetadata', {}).get(
                    'HTTPStatusCode'
                )
                code = error.response.get('Error', {}).get('Code')
                results['Object has no public access URL'] = (
                    status in {401, 403}
                    or code in {'AccessDenied', 'AllAccessDisabled'}
                )
            except BotoCoreError:
                pass

            try:
                with default_storage.open(object_name, 'rb') as stored_file:
                    results['Application storage download matches upload'] = (
                        stored_file.read() == payload
                    )
            except (BotoCoreError, OSError):
                pass
        except (BotoCoreError, OSError, ValueError):
            pass
        finally:
            if uploaded:
                try:
                    default_storage.delete(object_name)
                    results['Test object deleted'] = not default_storage.exists(
                        object_name
                    )
                except (BotoCoreError, OSError):
                    results['Test object deleted'] = False

        failed = False
        for check, passed in results.items():
            status = 'PASS' if passed else 'FAIL'
            self.stdout.write(f'{status}: {check}')
            failed = failed or not passed
        if failed:
            raise CommandError('One or more private storage checks failed.')
