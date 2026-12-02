# Medical Board release gate

Run this command before any Medical Board production release:

```powershell
.\.venv\Scripts\python.exe manage.py check_production_readiness --scope medical
```

The command deliberately fails closed. It does not change practitioner, licence,
application, payment, or document records.

## What is already configured

- `PNG_MEDICAL_BOARD` is an active regulatory body.
- Ten governed Medical Board pathways and form definitions exist for MD1, MD2,
  CHW1, CHWP, CHWF, MBSP, MBRN, MBAC, MBPF, and MBTC.
- Medical Board mobile schemas and repository folders are present.
- Staff office scope is derived from the approved `department` field only;
  personal names, email addresses, job titles, and usernames cannot grant
  Medical Board access.

## Required approval before public payment collection

The following paths are correctly marked as payment-controlled, but no fee
amount is seeded. An authorised Medical Board finance/policy owner must approve
the fee, effective date, currency, and evidence standard, then a System Admin
must enter it in **Workforce > Fee schedules** for the matching rule:

| Pathway | Fee rule |
| --- | --- |
| Medical Practitioner Renewal (MD2) | `MB_MEDICAL_RENEWAL` |
| CHW Registration (CHW1) | `MB_CHW_REGISTRATION` |
| CHW Provisional Licence (CHWP) | `MB_CHW_PROVISIONAL` |
| CHW Full Licence (CHWF) | `MB_CHW_FULL` |
| Medical Board Renewal Registration (MBRN) | `MB_RENEWAL_REGISTRATION` |
| Private Health Facility Checklist (MBPF) | `MB_PRIVATE_FACILITY` |

Do not create placeholder fee amounts. The readiness check will continue to
block release until active, approved `FeeSchedule` records are supplied.

## Mandatory go-live evidence

1. Resolve, archive with an approved reason, or verify each high-severity
   Medical Board missing-data review, every unlabelled source record, and every
   suspicious historic date against source documents.
2. Deploy to the NDOH production environment with PostgreSQL, `DEBUG=False`,
   HTTPS, secure cookies, HSTS, production SMTP, and staff MFA enabled.
3. Complete documented backup/restore, permission, UAT, vulnerability scan,
   penetration test, and staff training checks.
4. Obtain Medical Board and NDOH ICT release sign-off, then run the command
   above again. Only a clear result permits production activation.
