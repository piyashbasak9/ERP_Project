import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from django.test import SimpleTestCase


class ProductionDeployCheckTests(SimpleTestCase):
    def test_check_deploy_passes_with_production_mfa_environment(self):
        project_root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as temporary_directory:
            isolated_root = Path(temporary_directory) / 'project'
            shutil.copytree(
                project_root,
                isolated_root,
                ignore=shutil.ignore_patterns(
                    '.git',
                    '.venv',
                    '.env*',
                    '__pycache__',
                    '*.pyc',
                    'local_settings.py',
                    'test-results',
                    'private_media',
                    'staticfiles',
                ),
            )
            environment = os.environ.copy()
            environment.update({
                'DJANGO_SETTINGS_MODULE': 'ERP.settings',
                'DJANGO_ENV': 'production',
                'DJANGO_DEBUG': '0',
                'DJANGO_SECRET_KEY': 'production-check-only-' + 'x' * 80,
                'DJANGO_ALLOWED_HOSTS': 'erp.example.test',
                'DJANGO_CSRF_TRUSTED_ORIGINS': 'https://erp.example.test',
                'SECURE_PROXY_SSL': '1',
                'MFA_ENFORCEMENT_MODE': 'all',
                'MFA_ISSUER': 'ERP Deployment Check',
                'MFA_TOTP_VALID_WINDOW': '1',
                'DB_NAME': 'production_check',
                'DB_USER': 'production_check',
                'DB_PASSWORD': 'production-check-only',
                'DB_HOST': '127.0.0.1',
                'DB_SSLMODE': 'require',
                'S3_ENDPOINT_URL': 'https://storage.invalid',
                'S3_BUCKET_NAME': 'deployment-check',
                'S3_ACCESS_KEY_ID': 'deployment-check',
                'S3_SECRET_ACCESS_KEY': 'deployment-check',
                'S3_REGION': 'test',
            })
            result = subprocess.run(
                [sys.executable, 'manage.py', 'check', '--deploy'],
                cwd=isolated_root,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
                timeout=60,
            )
            storage_probe = subprocess.run(
                [
                    sys.executable,
                    '-c',
                    (
                        'import django; django.setup(); '
                        'from django.conf import settings; '
                        "assert settings.AWS_S3_ENDPOINT_URL == "
                        "'https://storage.invalid'; "
                        "assert settings.AWS_STORAGE_BUCKET_NAME == "
                        "'deployment-check'; "
                        "assert settings.AWS_S3_REGION_NAME == 'test'; "
                        "assert settings.AWS_QUERYSTRING_EXPIRE <= 300; "
                        "assert settings.STORAGES['default']['BACKEND'] == "
                        "'storages.backends.s3.S3Storage'"
                    ),
                ],
                cwd=isolated_root,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
                timeout=60,
            )

        self.assertEqual(
            result.returncode,
            0,
            msg=f'check --deploy failed:\n{result.stdout}\n{result.stderr}',
        )
        self.assertIn('System check identified no issues (0 silenced).', result.stdout)
        self.assertNotIn('WARNING', result.stdout + result.stderr)
        self.assertEqual(
            storage_probe.returncode,
            0,
            msg=f'Production storage settings were not loaded:\n{storage_probe.stderr}',
        )
