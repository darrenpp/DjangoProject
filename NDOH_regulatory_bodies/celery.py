"""Django Celery application shared by the web process and Docker worker."""
import os
from celery import Celery
os.environ.setdefault('DJANGO_SETTINGS_MODULE','NDOH_regulatory_bodies.settings')
app=Celery('NDOH_regulatory_bodies')
app.config_from_object('django.conf:settings',namespace='CELERY')
app.autodiscover_tasks()
