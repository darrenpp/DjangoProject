"""Apply the tested Medical Board review repair to an existing Docker image only."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import shutil
import subprocess
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    subprocess.run(args, check=True)


def function_text(text, name):
    start = text.index('def ' + name + '(')
    end = text.index('\n\ndef ', start + 5)
    return start, end, text[start:end]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('environment', choices=('uat', 'private'))
    args = parser.parse_args()
    image = 'regulatory-platform:' + args.environment
    backup = image + '-before-medical-review-' + datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')
    run('docker', 'tag', image, backup)
    context = Path(tempfile.mkdtemp(prefix='medical-review-docker-', dir=ROOT / '.codex_tmp'))
    payload = context / 'payload'
    container = 'regulatory-medical-review-build-' + uuid.uuid4().hex[:12]
    run('docker', 'create', '--name', container, '--entrypoint', '/bin/true', backup)
    existing = ('apps/dashboard/views.py', 'apps/common/record_views.py', 'apps/dashboard/staff_ai.py')
    try:
        for name in existing:
            target = payload / name
            target.parent.mkdir(parents=True, exist_ok=True)
            run('docker', 'cp', container + ':/app/' + name, str(target))
    finally:
        run('docker', 'rm', container)
    path = payload / 'apps/dashboard/views.py'
    text = path.read_text(encoding='utf-8')
    current = (ROOT / 'apps/dashboard/views.py').read_text(encoding='utf-8')
    statement = 'from apps.dashboard.review_queries import open_data_quality_reviews, receipt_scope_filter\n'
    if statement not in text:
        text = statement + text
    for name in ('_medical_receipt_filter', '_nursing_receipt_filter', '_data_quality_review_queryset_for_user', '_receipt_review_queryset_for_scope'):
        start, end, old = function_text(text, name)
        replacement = function_text(current, name)[2]
        text = text[:start] + replacement + text[end:]
    if '    medical_record_review_ids = list(' in text:
        start = text.index('    medical_record_review_ids = list(')
        end = text.index('\n    expiring_licenses = []', start)
        text = text[:start] + '    medical_missing_reviews = open_data_quality_reviews("medical")\n' + text[end:]
    path.write_text(text, encoding='utf-8')
    path = payload / 'apps/dashboard/staff_ai.py'
    text = path.read_text(encoding='utf-8')
    current_staff_ai = (ROOT / 'apps/dashboard/staff_ai.py').read_text(encoding='utf-8')
    text = text.replace('from django.db.models import Count, Q, Subquery', 'from django.db.models import Count, Max, Q, Subquery')
    statement = 'from apps.dashboard.review_queries import open_data_quality_reviews\n'
    if statement not in text:
        text = statement + text
    for name in ('_missing_review_queryset', 'build_staff_ai_context'):
        start, end, old = function_text(text, name)
        replacement = function_text(current_staff_ai, name)[2]
        text = text[:start] + replacement + text[end:]
    path.write_text(text, encoding='utf-8')
    path = payload / 'apps/common/record_views.py'
    text = path.read_text(encoding='utf-8')
    statement = 'from apps.workforce.services.medical_review_sync import medical_record_review_context, sync_medical_record_review\n'
    if statement not in text:
        text = statement + text
    marker = '                "can_update_records": record_is_in_scope and _can_update_records(request.user),'
    addition = '\n                "medical_record_review": medical_record_review_context(obj),'
    if addition not in text:
        if marker not in text:
            raise RuntimeError('Record detail context insertion point not found.')
        text = text.replace(marker, marker + addition, 1)
    marker = '            _mark_reports_stale_for_record_change(model, model_slug, obj, "create")'
    addition = '            sync_medical_record_review(obj, create=True, actor=request.user)\n'
    if addition not in text:
        if marker not in text:
            raise RuntimeError('Record create insertion point not found.')
        text = text.replace(marker, addition + marker, 1)
    path.write_text(text, encoding='utf-8')
    # Update actions may discover a new issue in a formerly complete record.
    update_marker = '            _save_supporting_documents_from_form(obj, form, request)\n            if old_values:'
    update_replacement = ('            _save_supporting_documents_from_form(obj, form, request)\n'
                          '            sync_medical_record_review(obj, create=True, actor=request.user)\n            if old_values:')
    if update_replacement not in text:
        if update_marker not in text:
            raise RuntimeError('Record update insertion point not found.')
        text = text.replace(update_marker, update_replacement, 1)
        path.write_text(text, encoding='utf-8')
    for name in (
        'apps/dashboard/review_queries.py', 'apps/dashboard/scoped_kpis.py',
        'apps/workforce/signals.py', 'apps/workforce/admin.py',
        'apps/workforce/services/medical_review_sync.py',
        'apps/workforce/management/commands/reconcile_medical_reviews.py',
        'apps/workforce/test_medical_review_sync.py', 'templates/records/detail.html',
    ):
        target = payload / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
    (context / 'Dockerfile').write_text('FROM ' + backup + '\nCOPY --chown=appuser:appuser payload/ /app/\n', encoding='utf-8')
    run('docker', 'build', '--tag', image, str(context))
    print('Medical Board review repair image:', image)
    print('Previous image retained:', backup)


if __name__ == '__main__':
    main()
