import io
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from core.accounts.models import Permission, Role, RolePermission, UserRole
from core.accounts.permission_utils import sync_permissions
from core.audit.models import AuditLog
from core.branch.forms import MemberForm, MemberKYCForm
from core.branch.models import Branch, Member, MemberKYC
from core.common.private_media import private_media_response
from core.common.upload_validation import validate_kyc_file
from core.configuration.models import (
    OrganizationConfiguration,
    SystemConfiguration,
)


def image_upload(*, image_format='PNG', name='upload.png'):
    output = io.BytesIO()
    Image.new('RGB', (12, 12), color=(30, 80, 120)).save(output, format=image_format)
    return SimpleUploadedFile(name, output.getvalue(), content_type='image/png')


class PrivateMemberStorageTests(TestCase):
    def setUp(self):
        self.media_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_dir.cleanup)
        self.media_settings = override_settings(
            MEDIA_ROOT=self.media_dir.name,
            DEBUG=True,
        )
        self.media_settings.enable()
        self.addCleanup(self.media_settings.disable)
        self.branch = Branch.objects.create(name='Storage Branch', code='STOR')
        self.other_branch = Branch.objects.create(
            name='Private Branch', code='PRIVATE'
        )
        self.user = get_user_model().objects.create_user(
            username='private-storage-user',
            password='A-strong-test-password-123',
            branch=self.branch,
        )
        self.member = Member.unscoped.create(
            branch=self.branch,
            member_code='STOR-001',
            first_name='Local',
            last_name='Photo',
        )
        sync_permissions()

    def grant_routes(self, *route_names):
        role = Role.objects.create(name=f'storage-role-{Role.objects.count()}')
        for route_name in route_names:
            permission = Permission.objects.get(route_name=route_name)
            RolePermission.objects.create(role=role, permission=permission)
        UserRole.objects.create(user=self.user, role=role)

    def test_member_and_kyc_images_are_validated_reencoded_and_randomly_named(self):
        request = RequestFactory().post('/branch/members/add/')
        request.user = self.user
        request.active_branch_id = None
        member_form = MemberForm(
            data={
                'branch': self.branch.pk,
                'first_name': 'Photo',
                'last_name': 'Member',
                'admission_date': '2026-01-01',
                'admission_fee': '0.00',
            },
            files={'photo': image_upload()},
            request=request,
        )

        self.assertTrue(member_form.is_valid(), member_form.errors)
        photo = member_form.cleaned_data['photo']
        self.assertEqual(photo.read(3), b'\xff\xd8\xff')
        self.assertEqual(photo.name, 'member-photo.jpg')

        kyc_form = MemberKYCForm(
            data={'document_type': MemberKYC.DOC_TYPE_PHOTO},
            files={'file': image_upload(name='../original.png')},
        )
        self.assertTrue(kyc_form.is_valid(), kyc_form.errors)
        document = kyc_form.save(commit=False)
        document.member = self.member
        document.save()

        self.assertEqual(document.mime_type, 'image/jpeg')
        self.assertTrue(document.file.name.startswith('members/kyc/'))
        self.assertNotIn('original', document.file.name)
        self.assertEqual(document.file.read(3), b'\xff\xd8\xff')
        self.assertNotEqual(
            Member.photo.field.generate_filename(self.member, 'same.jpg'),
            Member.photo.field.generate_filename(self.member, 'same.jpg'),
        )

    def test_invalid_signature_and_oversized_uploads_are_rejected(self):
        invalid = SimpleUploadedFile(
            'fake.png', b'not-an-image', content_type='image/png'
        )
        with self.assertRaises(ValidationError):
            validate_kyc_file(invalid)

        oversized = SimpleUploadedFile(
            'large.pdf',
            b'%PDF-' + (b'x' * (2 * 1024 * 1024)),
            content_type='application/pdf',
        )
        with self.assertRaises(ValidationError):
            validate_kyc_file(oversized)

    def test_private_download_is_authenticated_branch_scoped_stream_and_audited(self):
        self.member.photo.save('portrait.jpg', ContentFile(b'\xff\xd8\xffsample'))
        self.grant_routes('Module_Members_photo')
        photo_url = reverse(
            'branch:Module_Members_photo', args=[self.member.pk]
        )
        self.client.force_login(self.user)

        response = self.client.get(photo_url)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.streaming)
        self.assertNotIn('Location', response)
        self.assertIn('private, no-store', response['Cache-Control'])
        self.assertEqual(
            b''.join(response.streaming_content),
            b'\xff\xd8\xffsample',
        )
        self.assertTrue(
            AuditLog.objects.filter(
                action='Download',
                entity_name='MemberPhoto',
                entity_id=str(self.member.pk),
            ).exists()
        )

        outsider = Member.unscoped.create(
            branch=self.other_branch,
            member_code='OTHER-001',
            first_name='Other',
            last_name='Branch',
        )
        outsider.photo.save('outsider.jpg', ContentFile(b'\xff\xd8\xffhidden'))
        outsider_url = reverse(
            'branch:Module_Members_photo', args=[outsider.pk]
        )
        self.assertEqual(self.client.get(outsider_url).status_code, 404)

        other_branch_user = get_user_model().objects.create_user(
            username='other-branch-download-user',
            password='A-strong-test-password-123',
            branch=self.other_branch,
        )
        role = Role.objects.create(name='other-branch-download-role')
        permission = Permission.objects.get(route_name='Module_Members_photo')
        RolePermission.objects.create(role=role, permission=permission)
        UserRole.objects.create(user=other_branch_user, role=role)
        self.client.force_login(other_branch_user)
        self.assertEqual(self.client.get(photo_url).status_code, 404)

        unprivileged = get_user_model().objects.create_user(
            username='no-download-permission',
            password='A-strong-test-password-123',
            branch=self.branch,
        )
        self.client.force_login(unprivileged)
        self.assertEqual(self.client.get(photo_url).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(photo_url).status_code, 302)

    def test_member_photo_upload_and_download_work_in_local_private_storage(self):
        self.grant_routes('Module_Members_add', 'Module_Members_photo')
        self.client.force_login(self.user)

        response = self.client.post(
            reverse('branch:Module_Members_add'),
            {
                'branch': self.branch.pk,
                'first_name': 'Uploaded',
                'last_name': 'Photo',
                'admission_date': '2026-01-01',
                'admission_fee': '0.00',
                'photo': image_upload(name='portrait.png'),
            },
        )

        self.assertEqual(response.status_code, 302)
        member = Member.unscoped.get(first_name='Uploaded', last_name='Photo')
        self.assertTrue(Path(self.media_dir.name, member.photo.name).is_file())
        self.assertEqual(member.photo.read(3), b'\xff\xd8\xff')

        download = self.client.get(
            reverse('branch:Module_Members_photo', args=[member.pk])
        )
        self.assertEqual(download.status_code, 200)
        self.assertTrue(download.streaming)
        self.assertNotIn('Location', download)
        self.assertEqual(
            b''.join(download.streaming_content)[:3],
            b'\xff\xd8\xff',
        )
        self.assertTrue(
            AuditLog.objects.filter(
                action='Download',
                entity_name='MemberPhoto',
                entity_id=str(member.pk),
            ).exists()
        )

    def test_object_storage_download_streams_without_creating_a_signed_url(self):
        class PrivateObjectStorage:
            def url(self, *_args, **_kwargs):
                raise AssertionError('Private object URLs must never be returned.')

            def listdir(self, *_args, **_kwargs):
                raise AssertionError('Private object listings must not be exposed.')

        stored_file = SimpleNamespace(
            storage=PrivateObjectStorage(),
            open=lambda _mode: io.BytesIO(b'private object'),
        )

        response = private_media_response(
            stored_file,
            content_type='application/octet-stream',
            filename='private-document.bin',
            audit_entity='PrivateObject',
            audit_id='private-object-1',
        )

        self.assertTrue(response.streaming)
        self.assertNotIn('Location', response)
        self.assertEqual(
            b''.join(response.streaming_content),
            b'private object',
        )

    def test_configuration_logo_downloads_are_audited(self):
        self.grant_routes('Module_Settings_system_logo')
        system_configuration = SystemConfiguration.objects.create()
        system_configuration.logo.save('system-logo.png', image_upload())
        organization_configuration = OrganizationConfiguration.objects.create()
        organization_configuration.logo.save('organization-logo.png', image_upload())
        self.client.force_login(self.user)

        for route_name, entity_name, entity_id in (
            (
                'Module_Settings_system_logo',
                'SystemConfigurationLogo',
                system_configuration.pk,
            ),
            (
                'Module_Settings_organization_logo',
                'OrganizationConfigurationLogo',
                organization_configuration.pk,
            ),
        ):
            with self.subTest(route=route_name):
                response = self.client.get(reverse(f'configuration:{route_name}'))
                self.assertEqual(response.status_code, 200)
                self.assertNotIn('Location', response)
                self.assertTrue(
                    AuditLog.objects.filter(
                        action='Download',
                        entity_name=entity_name,
                        entity_id=str(entity_id),
                    ).exists()
                )

    def test_kyc_upload_and_download_keep_private_local_development_flow(self):
        self.grant_routes(
            'Module_Members_kyc',
            'Module_Members_kyc_file',
        )
        self.client.force_login(self.user)

        upload_response = self.client.post(
            reverse('branch:Module_Members_kyc', args=[self.member.pk]),
            {
                'document_type': MemberKYC.DOC_TYPE_PHOTO,
                'document_number': '',
                'notes': '',
                'file': image_upload(name='identity.png'),
            },
        )
        self.assertEqual(upload_response.status_code, 302)
        document = MemberKYC.objects.get(member=self.member)
        self.assertEqual(document.mime_type, 'image/jpeg')
        self.assertTrue(Path(self.media_dir.name, document.file.name).is_file())

        response = self.client.get(
            reverse('branch:Module_Members_kyc_file', args=[document.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('Location', response)
        self.assertEqual(
            b''.join(response.streaming_content)[:3],
            b'\xff\xd8\xff',
        )
        self.assertTrue(
            AuditLog.objects.filter(
                action='Download',
                entity_name='MemberKYC',
                entity_id=str(document.pk),
            ).exists()
        )


class CopyMemberFilesCommandTests(TestCase):
    class MemoryStorage:
        def __init__(self, *, fail_names=()):
            self.files = {}
            self.fail_names = set(fail_names)

        def exists(self, name):
            return name in self.files

        def save(self, name, content):
            if name in self.fail_names:
                raise OSError('simulated object-store failure')
            self.files[name] = content.read()
            return name

    def setUp(self):
        self.media_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_dir.cleanup)
        self.branch = Branch.objects.create(name='Copy Branch', code='COPY')
        self.member = Member.unscoped.create(
            branch=self.branch,
            member_code='COPY-001',
            first_name='Copy',
            last_name='Member',
        )

    def test_dry_run_idempotence_and_per_file_failure_reporting(self):
        with override_settings(MEDIA_ROOT=self.media_dir.name):
            source = Path(self.media_dir.name, 'members/photos')
            source.mkdir(parents=True, exist_ok=True)
            member_name = 'members/photos/copy-source.jpg'
            (source / 'copy-source.jpg').write_bytes(b'\xff\xd8\xffphoto')
            self.member.photo.name = member_name
            self.member.save(update_fields=['photo'])
            storage = self.MemoryStorage(fail_names={member_name})

            output = io.StringIO()
            error_output = io.StringIO()
            with patch(
                'core.branch.management.commands.copy_member_files_to_s3.default_storage',
                storage,
            ):
                call_command(
                    'copy_member_files_to_s3',
                    '--dry-run',
                    stdout=output,
                    stderr=error_output,
                )
                self.assertIn('Would copy 1 member files.', output.getvalue())
                self.assertEqual(storage.files, {})

                output = io.StringIO()
                error_output = io.StringIO()
                with self.assertRaisesRegex(
                    CommandError, 'Could not copy 1 member files'
                ):
                    call_command(
                        'copy_member_files_to_s3',
                        stdout=output,
                        stderr=error_output,
                    )
                self.assertIn('Could not copy 1 files', error_output.getvalue())
                self.assertIn(
                    'simulated object-store failure', error_output.getvalue()
                )

                storage.fail_names.clear()
                call_command(
                    'copy_member_files_to_s3', stdout=io.StringIO()
                )
                self.assertEqual(storage.files[member_name], b'\xff\xd8\xffphoto')
                output = io.StringIO()
                call_command('copy_member_files_to_s3', stdout=output)
                self.assertIn('Copied 0 member files.', output.getvalue())
