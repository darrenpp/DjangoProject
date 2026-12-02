from django.contrib import admin
from .models import Membership, SigningCertificate
# Only membership administration is exposed; documents never enter general admin/search.
admin.site.register(Membership)

admin.site.register(SigningCertificate)
