# Renewal capture and controlled cleansing

## Use the existing renewal paths

NDOH already has NC3 nursing renewals (`/workforce/register/forms/NC3/`) and medical renewal forms MD2 / MBRN (`/workforce/register/medical-board/MBRN/`). Use the board-approved form for the practitioner category. A renewal is another application for an existing practitioner, not another practitioner registration. Keep correspondence records separate from these regulatory applications.

Capture these items for each renewal:

- Existing platform practitioner ID, board/cadre and source registration number; match on verified identifiers. Confirm name and date of birth against evidence. Never auto-merge by name or phone alone, and never manufacture an identifier.
- Renewal form, application ID, previous licence reference, explicit requested/approved validity period and submission source. Preserve the original application and every historical renewal instead of overwriting history.
- Current contact/employment details as proposed updates, with reviewer approval before changing the practitioner master record.
- Supporting documents, applicable professional/competency evidence, declarations and reviewer identity checks.
- Payment reference, date, amount, verified receipt and reconciliation status. A payment or ATP collection line is evidence, not authority to approve or renew a licence.
- Decision, deciding officer, decision date/reasons, authorised validity dates, issued certificate number, delivery and collection records. Issue only after approval; the existing NC3 certificate workflow requires an approved, linked practitioner and explicitly authorised dates.

At intake, stop an exact repeat submission using an idempotency key, and send overlapping or same-practitioner/same-period applications to review. Rejected applications and different periods must remain distinct. Periodicity and fee rules should come from the applicable board's approved policy; do not infer a universal calendar-year renewal or auto-extend expired licences.

## Clean in a staged, reviewable process

1. Preserve the source spreadsheet/paper scan, source workbook/sheet/row and raw payload. Run existing `preview_import_intelligence --file FILE --output NEW_REPORT.json` before import. The platform also has the HEO-specific `preview_heo_import_cleansing` tool; do not apply HEO rules to nursing renewals.
2. Standardise column mappings, whitespace, controlled category/province values and unambiguous dates. Keep registration and practitioner identifiers as strings, retaining leading zeroes. Retain source values alongside proposed corrections. Leave ambiguous dates and missing identity fields unresolved rather than inventing values.
3. Match by board + verified registration/practitioner identity. Separate source-row duplicates, duplicate practitioner candidates and legitimate renewal history. Queue ambiguous matches and conflicting identifiers for an authorised officer.
4. Review missing links, identities, validity periods and possible duplicate periods. Correct only from source evidence, recording before/after values, evidence, actor and time through existing approved correction/review workflows.
5. Reconcile staged, imported, quarantined and rejected row counts and payment totals against the source. Keep an import batch ID/idempotency key so reruns do not create duplicate history.
6. Report unique practitioners separately from applications received, renewals approved, certificates issued and money collected. An approved historical renewal is not necessarily a currently valid licence.

## New read-only audit

Run `python manage.py audit_renewal_capture --output NEW_REPORT.json` to inspect existing NC3, MD2 and MBRN applications. The command never updates, merges, deletes or issues records, and refuses to overwrite its report. Reports contain application IDs and issue codes, not names, dates of birth or document text.

It flags missing/broken practitioner links, identity status other than verified, missing or invalid explicit `payload.atp_certificate` validity snapshots, and possible same-practitioner/form/period duplicates among non-rejected applications. Missing certificate dates are normal before approval in some workflows and may be stored elsewhere for legacy/medical records: this flag means evidence/mapping review, not automatic rejection or proof of bad data. Unknown periods are not inferred from submission dates. Cross-form overlaps, payment reconciliation and all historical spreadsheet staging rows require the existing specialist review tools and source evidence; this audit does not claim to resolve them.

This release adds the diagnostic audit and operating guide; it does not rewrite existing renewal forms or automatically cleanse live data. The next renewal enhancement should add a structured renewal period/prior-licence link and a review queue with staff-approved corrections, using the existing application, identity and certificate services.
