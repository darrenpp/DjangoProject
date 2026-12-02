"""Refresh saved Medical Board analytics after the all-cadre coverage correction."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import import_recent_midwives  # Configure this project's Django environment.
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone
from apps.dashboard import reports
from apps.dashboard.models import GeneratedReportArtifact
from apps.dashboard.report_freshness import mark_report_data_changed, mark_report_generated
from apps.workforce.models import AuditLog

BASE = Path(__file__).resolve().parents[1]
OUTPUT = BASE / 'generated_reports' / 'medical_cadre_update_20261127'
BUILDERS = {
    ('monthly_analytics', '.pdf'): ('Medical_Board_PHA_Report.pdf', reports.build_monthly_analytics_pdf),
    ('monthly_analytics', '.xlsx'): ('Medical_Board_Monthly.xlsx', reports.build_monthly_analytics_excel),
    ('yearly_analytics', '.pdf'): ('Medical_Board_Yearly.pdf', reports.build_yearly_analytics_pdf),
    ('yearly_analytics', '.xlsx'): ('Medical_Board_Yearly.xlsx', reports.build_yearly_analytics_excel),
    ('financial_forecast', '.pdf'): ('Medical_Board_Financial.pdf', reports.build_financial_forecast_pdf),
    ('financial_forecast', '.xlsx'): ('Medical_Board_Financial.xlsx', reports.build_financial_forecast_excel),
    ('financial_forecast', '.docx'): ('Medical_Board_Financial.docx', reports.build_financial_forecast_docx),
}


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    content = {}
    for key, (filename, builder) in BUILDERS.items():
        content[key] = builder('medical')
        (OUTPUT / filename).write_bytes(content[key])
        print('Generated', filename, flush=True)
    briefs = {
        'minister_brief': (BASE / 'docs' / 'NDOH_Regulatory_Bodies_Online_Workforce_System_Brief_Minister_Updated.docx').read_bytes(),
        'registrar_secretary_brief': (BASE / 'docs' / 'NDOH_Regulatory_Bodies_Online_Workforce_System_Brief.docx').read_bytes(),
    }
    changed = []
    with transaction.atomic():
        for artifact in GeneratedReportArtifact.objects.select_for_update().all():
            data = briefs.get(artifact.report_key) if artifact.scope in {'all', 'medical'} else None
            if artifact.scope == 'medical':
                data = content.get((artifact.report_key, Path(artifact.filename).suffix.lower()), data)
            if data is None:
                continue
            old_file = artifact.file.name
            old_time = artifact.generated_at.isoformat()
            # Save to a new storage object; retain the previous file as audit evidence.
            artifact.file.save(artifact.filename, ContentFile(data), save=False)
            artifact.generated_at = timezone.now()
            artifact.save(update_fields=['file', 'generated_at'])
            AuditLog.objects.create(action='refresh_report_cadre_coverage', entity_type='GeneratedReportArtifact',
                entity_id=str(artifact.pk), old_values_json={'file': old_file, 'generated_at': old_time},
                new_values_json={'file': artifact.file.name, 'reason': 'User requested all supplied Medical Board cadres in reports',
                                 'source_rows': 5110, 'registry_or_financial_totals_changed': False})
            changed.append(artifact.pk)
    mark_report_data_changed(scope='medical', reason='Report definitions now include all supplied source cadres separately from registry totals', source_label='Medical Board cadre coverage correction')
    for report_key in ['monthly_analytics', 'yearly_analytics', 'financial_forecast']:
        mark_report_generated(report_key, scope='medical', output_label='All supplied Medical Board cadre coverage refreshed')
    for report_key in briefs:
        mark_report_generated(report_key, scope='all', output_label='All supplied Medical Board cadre coverage refreshed')
    print('Updated saved report URLs:', sorted(changed), flush=True)


if __name__ == '__main__':
    main()
