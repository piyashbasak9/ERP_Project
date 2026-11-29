from django.conf import settings
from django.core.files.storage import FileSystemStorage, default_storage
from django.core.management.base import BaseCommand

from core.branch.models import Member, MemberKYC


class Command(BaseCommand):
    help = 'Copy existing member photos and KYC files from private local storage to configured object storage.'

    def handle(self, *args, **options):
        copied = 0
        local_storage = FileSystemStorage(location=settings.MEDIA_ROOT)
        for member in Member.unscoped.exclude(photo=''):
            if member.photo:
                name = member.photo.name
                if local_storage.exists(name) and not default_storage.exists(name):
                    with local_storage.open(name, 'rb') as source:
                        default_storage.save(name, source)
                    copied += 1
        for document in MemberKYC.objects.select_related('member').exclude(file=''):
            if document.file:
                name = document.file.name
                if local_storage.exists(name) and not default_storage.exists(name):
                    with local_storage.open(name, 'rb') as source:
                        default_storage.save(name, source)
                    copied += 1
        self.stdout.write(self.style.SUCCESS(f'Copied {copied} member files.'))
