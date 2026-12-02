"""Read-only renewal checks. Never merges practitioners or changes licence status."""
from collections import defaultdict
from datetime import date
RENEWAL_CODES = {'NC3', 'MD2', 'MBRN'}

def audit_renewals(applications):
    issues, periods = [], defaultdict(list)
    total = 0
    for application in applications:
        if application.form_code not in RENEWAL_CODES:
            continue
        total += 1
        flags = []
        if not application.content_type_id or not application.object_id or application.professional is None:
            flags.append('missing_or_broken_practitioner_link')
        if application.identity_verification_status != 'verified':
            flags.append('identity_not_verified')
        payload = application.payload if isinstance(application.payload, dict) else {}
        snapshot = payload.get('atp_certificate', {})
        snapshot = snapshot if isinstance(snapshot, dict) else {}
        start, end = snapshot.get('valid_from'), snapshot.get('valid_until')
        parsed_start = parsed_end = None
        if not start or not end:
            flags.append('missing_explicit_renewal_period')
        else:
            try:
                parsed_start, parsed_end = date.fromisoformat(str(start)), date.fromisoformat(str(end))
                if parsed_end <= parsed_start:
                    flags.append('invalid_renewal_period')
            except ValueError:
                flags.append('invalid_renewal_period')
        if application.status != 'rejected' and parsed_start and parsed_end and parsed_end > parsed_start and application.content_type_id and application.object_id:
            periods[(application.content_type_id, application.object_id, application.form_code, str(parsed_start), str(parsed_end))].append(application.pk)
        if flags:
            issues.append({'application_id': application.pk, 'form_code': application.form_code, 'issues': flags})
    duplicates = [ids for ids in periods.values() if len(ids) > 1]
    return {'applications_checked': total, 'applications_with_issues': len(issues), 'issues': issues,
        'possible_duplicate_periods': duplicates,
        'note': 'Missing period means no explicit atp_certificate validity snapshot; review source evidence before correction. No data changed.'}
