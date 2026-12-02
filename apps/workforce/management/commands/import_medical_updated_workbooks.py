import json
from collections import Counter
from pathlib import Path
from django.core.management.base import BaseCommand,CommandError
from apps.workforce.models import AuditLog
from apps.workforce.services.medical_updated_import import parse_workbook,import_plan

class Command(BaseCommand):
    help='Preview or import Medical Board updated workbooks into private typed review fields, never into the active register.'
    def add_arguments(self,parser):
        parser.add_argument('--source-dir',required=True)
        parser.add_argument('--apply',action='store_true')
        parser.add_argument('--output',required=True,help='New reconciliation JSON report path; contains aggregate counts only.')
    def handle(self,*args,**options):
        output=Path(options['output'])
        if output.exists():raise CommandError('Refusing to overwrite an existing reconciliation report.')
        paths=sorted(Path(options['source_dir']).glob('*.xlsx'),key=lambda p:int(p.name.split('.')[0]))
        if not paths:raise CommandError('No source workbooks found.')
        plans=[parse_workbook(path) for path in paths]
        reports=[]
        for plan in plans:
            issues=Counter(issue for sheet in plan['sheets'] for row in sheet['rows'] for issue in row['issues'])
            report={'file':Path(plan['path']).name,'sha256':plan['sha256'],'rows':plan['rows'],'periods':plan['periods'],'issues':dict(issues),
                'sheets':[{'sheet':sheet['name'],'rows':len(sheet['rows']),'header_row':sheet['header_row'],'skipped':sheet['skipped']} for sheet in plan['sheets']]}
            if options['apply']:
                batch,created=import_plan(plan)
                report.update(batch_id=batch.pk,created=created,summary=batch.summary)
                if created:AuditLog.objects.create(action='medical_source_import',entity_type='DataImportBatch',entity_id=str(batch.pk),new_values_json={'sha256':plan['sha256'],'summary':batch.summary})
            reports.append(report)
            self.stdout.write(f"{report['file']}: {report['rows']} review rows, {report['periods']} historical period observations")
        summary={'mode':'apply' if options['apply'] else 'preview','workbooks':reports,'total_source_rows':sum(r['rows'] for r in reports),'total_periods':sum(r['periods'] for r in reports),'active_practitioners_created':0,'licences_approved':0}
        output.parent.mkdir(parents=True,exist_ok=True)
        output.write_text(json.dumps(summary,indent=2),encoding='utf-8')
        self.stdout.write(f"Totals: {summary['total_source_rows']} source rows / {summary['total_periods']} period observations. No active practitioner or licence approvals created.")
