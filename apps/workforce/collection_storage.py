from pathlib import Path

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class CollectionEvidenceStorage(FileSystemStorage):
    """Signed pages are served only through the staff-authorised view."""

    @property
    def base_location(self):
        return str(getattr(settings, 'PRIVATE_COLLECTION_ROOT', Path(settings.MEDIA_ROOT).parent / 'private_collections'))

    @property
    def location(self):
        return self.base_location

    def url(self, name):
        raise ValueError('Collection evidence requires an authenticated download.')
