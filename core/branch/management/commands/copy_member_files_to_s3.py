from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings
from django.core.files.storage import FileSystemStorage, default_storage
from django.core.management.base import BaseCommand, CommandError

from core.branch.models import Member, MemberKYC


class Command(BaseCommand):
    help = 'Copy existing member photos and KYC files from private local storage to configured object storage.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='List eligible local files without copying them.',
        )

    def handle(self, *args, **options):
        if isinstance(default_storage, FileSystemStorage):
            raise CommandError(
                'The default storage is local. Configure private object storage before copying files.'
            )

        dry_run = options['dry_run']
        copied = 0
        failed = []
        local_storage = FileSystemStorage(location=settings.MEDIA_ROOT)
        for member in Member.unscoped.exclude(photo=''):
            if member.photo:
                copied += self._copy_file(
                    local_storage, member.photo.name, dry_run, failed
                )
        for document in MemberKYC.objects.select_related('member').exclude(file=''):
            if document.file:
                copied += self._copy_file(
                    local_storage, document.file.name, dry_run, failed
                )
        action = 'Would copy' if dry_run else 'Copied'
        self.stdout.write(f'{action} {copied} member files.')
        if failed:
            self.stderr.write(self.style.ERROR(f'Could not copy {len(failed)} files:'))
            for name, error in failed:
                self.stderr.write(f'  {name}: {error}')
            raise CommandError(f'Could not copy {len(failed)} member files.')

    def _copy_file(self, local_storage, name, dry_run, failed):
        try:
            if not local_storage.exists(name):
                raise FileNotFoundError('source file does not exist')
            if default_storage.exists(name):
                return False
            if not dry_run:
                with local_storage.open(name, 'rb') as source:
                    saved_name = default_storage.save(name, source)
                if saved_name != name:
                    raise OSError('destination storage changed the file name')
            return True
        except (BotoCoreError, ClientError, OSError) as error:
            failed.append((name, str(error)))
            return False
