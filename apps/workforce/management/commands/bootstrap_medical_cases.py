from django.core.management.base import BaseCommand
from apps.workforce.models import Application
from apps.workforce.services.medical_case_workflow import seed_configuration,ensure_case
class Command(BaseCommand):
    help='Create unapproved reference policies and empty role groups; optionally initialise eligible pending cases.'
    def add_arguments(self,parser):parser.add_argument('--pending',action='store_true')
    def handle(self,*args,**options):
        seed_configuration();count=0
        if options['pending']:
            for application in Application.objects.filter(status='pending',form_code__in=['CHW1','CHWP','CHWF','MD1','HEO1','MBSP','MD2','MBRN']).prefetch_related('professional'):
                if ensure_case(application):count+=1
        self.stdout.write(f'Unapproved reference policies and unassigned workflow groups prepared. Eligible pending cases: {count}. No decisions issued.')
