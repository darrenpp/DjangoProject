from datetime import date
from types import SimpleNamespace
from django.test import SimpleTestCase
from apps.workforce.services.renewal_capture_audit import audit_renewals

class RenewalCaptureAuditTests(SimpleTestCase):
    def row(self,pk,**kwargs):
        data=dict(pk=pk,form_code='NC3',content_type_id=1,object_id=10,professional=object(),identity_verification_status='verified',
            status='pending',payload={'atp_certificate':{'valid_from':'2026-01-01','valid_until':'2026-12-31'}})
        data.update(kwargs);return SimpleNamespace(**data)
    def test_duplicates_are_flagged_without_merging(self):
        report=audit_renewals([self.row(1),self.row(2),self.row(3,form_code='MD1')])
        self.assertEqual(report['applications_checked'],2)
        self.assertEqual(report['possible_duplicate_periods'],[[1,2]])
    def test_missing_links_and_unknown_period_require_review(self):
        row=self.row(1,professional=None,identity_verification_status='pending',payload={})
        report=audit_renewals([row])
        self.assertEqual(len(report['issues'][0]['issues']),3)
        self.assertEqual(row.payload,{})
    def test_different_periods_and_rejected_applications_are_not_duplicates(self):
        report=audit_renewals([self.row(1),self.row(2,status='rejected'),self.row(3,payload={'atp_certificate':{'valid_from':'2027-01-01','valid_until':'2027-12-31'}})])
        self.assertEqual(report['possible_duplicate_periods'],[])
    def test_invalid_dates_flagged(self):
        report=audit_renewals([self.row(1,payload={'atp_certificate':{'valid_from':'2026-12-31','valid_until':'2026-01-01'}})])
        self.assertIn('invalid_renewal_period',report['issues'][0]['issues'])
