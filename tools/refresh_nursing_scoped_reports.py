"""Refresh Nursing Council report files without changing Medical Board reports."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import import_recent_midwives
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone
from apps.dashboard import reports
from apps.dashboard.models import GeneratedReportArtifact
from apps.dashboard.nursing_report_coverage import build_nursing_source_coverage
from apps.dashboard.nursing_totals_report import build_nursing_totals_payload, render_nursing_totals
from apps.dashboard.atp_gender_report import build_atp_gender_payload, render_atp_gender_pdf
from apps.dashboard.report_freshness import mark_report_generated
from apps.workforce.models import AuditLog

BASE = Path(__file__).resolve().parents[1]
OUTPUT = BASE / 'generated_reports' / 'nursing_scoped_update_20261127'


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    content = {}
    for key, ext, filename, builder in [
        ('monthly_analytics', '.pdf', 'Nursing_Council_PHA.pdf', reports.build_monthly_analytics_pdf),
        ('monthly_analytics', '.xlsx', 'Nursing_Council_Monthly.xlsx', reports.build_monthly_analytics_excel),
        ('yearly_analytics', '.pdf', 'Nursing_Council_Yearly.pdf', reports.build_yearly_analytics_pdf),
        ('yearly_analytics', '.xlsx', 'Nursing_Council_Yearly.xlsx', reports.build_yearly_analytics_excel),
        ('financial_forecast', '.pdf', 'Nursing_Council_Financial.pdf', reports.build_financial_forecast_pdf),
        ('financial_forecast', '.xlsx', 'Nursing_Council_Financial.xlsx', reports.build_financial_forecast_excel),
        ('financial_forecast', '.docx', 'Nursing_Council_Financial.docx', reports.build_financial_forecast_docx),
    ]:
        content[(key, ext)] = builder('nursing')
        (OUTPUT / filename).write_bytes(content[(key, ext)])
        print('Generated', filename, flush=True)
    special = {
        'gender': render_atp_gender_pdf(build_atp_gender_payload()),
        'totals': render_nursing_totals(build_nursing_totals_payload(), 'pdf'),
        'registered_xlsx': reports.build_registered_nurses_excel(),
    }
    for key, data in special.items():
        (OUTPUT / (key + ('.xlsx' if key.endswith('xlsx') else '.pdf'))).write_bytes(data)
    briefs = {
        'minister_brief': (BASE / 'docs' / 'NDOH_Regulatory_Bodies_Online_Workforce_System_Brief_Minister_Updated.docx').read_bytes(),
        'registrar_secretary_brief': (BASE / 'docs' / 'NDOH_Regulatory_Bodies_Online_Workforce_System_Brief.docx').read_bytes(),
    }
    coverage = build_nursing_source_coverage()
    changed = []
    with transaction.atomic():
        for artifact in GeneratedReportArtifact.objects.select_for_update().filter(scope__in=['nursing', 'all']):
            data = briefs.get(artifact.report_key) if artifact.scope == 'all' else content.get((artifact.report_key, Path(artifact.filename).suffix.lower()))
            if artifact.scope == 'nursing' and artifact.report_key == 'registered_nurses':
                if 'Gender_Distribution' in artifact.filename:
                    data = special['gender']
                elif 'Nurses_and_Midwives_Totals' in artifact.filename:
                    data = special['totals']
                elif artifact.filename.endswith('.xlsx'):
                    data = special['registered_xlsx']
                else:
                    raise ValueError(f'Unknown nursing report format: {artifact.filename}')
            if data is None:
                continue
            old_file = artifact.file.name
            artifact.file.save(artifact.filename, ContentFile(data), save=False)
            artifact.generated_at = timezone.now()
            artifact.save(update_fields=['file', 'generated_at'])
            assert artifact.file.storage.exists(artifact.file.name)
            AuditLog.objects.create(action='refresh_nursing_scoped_coverage', entity_type='GeneratedReportArtifact',
                entity_id=str(artifact.pk), old_values_json={'file': old_file},
                new_values_json={'file': artifact.file.name, 'scope': artifact.scope,
                                 'nursing_source_rows': coverage['total'], 'medical_data_added_to_nursing_reports': False})
            changed.append(artifact.pk)
    for key in ['monthly_analytics', 'yearly_analytics', 'financial_forecast', 'registered_nurses']:
        mark_report_generated(key, scope='nursing', output_label='Nursing-only source coverage refreshed')
    for key in briefs:
        mark_report_generated(key, scope='all', output_label='Separate Nursing Council and Medical Board sections refreshed')
    print('Nursing source coverage:', coverage['total'], 'rows;', coverage['under_review'], 'under review;', coverage['duplicates'], 'duplicates', flush=True)
    print('Updated saved reports:', sorted(changed), flush=True)


if __name__ == '__main__':
    main()
