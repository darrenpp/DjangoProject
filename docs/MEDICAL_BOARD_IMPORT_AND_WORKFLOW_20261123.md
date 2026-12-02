# Medical Board import and workflow ? 23 November 2026

## Completed import

All 13 supplied workbooks were copied into private source storage and imported into typed Medical Board source-review fields in the local `ndoh_registry` database. These are source observations, not unique practitioners or approved licences. Original source columns, duplicate headings, row numbers, formulas and workbook checksums remain available for reconciliation. Blank formatting rows and repeated headers were excluded.

- 5,110 source rows: 4,967 awaiting review; 143 exact duplicates retained.
- 36 historical year/payment observations.
- 1,539 rows flagged for possible overlap with existing imported identifiers; these are candidates, not confirmed identity matches.
- 517 doctor records and 143,492 existing licence/source records remained unchanged.
- 13 new batches (44?56); repeat import created no additional batches or rows.
- Pre-import PostgreSQL custom-format backup: `backups/medical-board-preimport-20261123.dump`; archive readability checked.

| Workbook | Source rows | Historical observations | Batch |
|---|---:|---:|---:|
| 1. OVERSEAS DATABASE REGISTRATION 2026 updated.xlsx | 425 | 0 | 58 |
| 2. MBBS MEDICAL PRACTITIONERS 2026 updated.xlsx | 199 | 0 | 59 |
| 3. MLTMLA  - MEDICAL LAB TECHICIAN-MEDICAL LAB ASSISTANCE 2026 updated.xlsx | 695 | 21 | 60 |
| 4. HEO  - HEALTH EXTENSION OFFICER 2026 updated.xlsx | 1150 | 0 | 61 |
| 5. DENTAL THERAPIST 2026 updated.xlsx | 6 | 0 | 62 |
| 6. BDS DENTAL PRACTIONERS 2026 updated.xlsx | 56 | 0 | 63 |
| 7. MIT RADIOGRAPHER 2026 updated.xlsx | 6 | 0 | 64 |
| 8. PHYSIOTHERAPIST 2026 updated.xlsx | 34 | 0 | 65 |
| 9. ATO - ANATHESTIC TECHICIAN OFFICER 2026 updated.xlsx | 77 | 0 | 66 |
| 10. ATO ANAESTHESTICS 2026 updated.xlsx | 256 | 1 | 67 |
| 11. CLINICAL-EYE GLASSES 2026 updated.xlsx | 70 | 0 | 68 |
| 12. EHO All Environment Health Officer 2026 updated.xlsx | 1865 | 14 | 69 |
| 13. EHO added lsting 2026 updated.xlsx | 271 | 0 | 70 |

## Where officers work

Open `/dashboard/medical-board/`, then **Review recent imports**. Direct URL: `/dashboard/medical-board/import-review/`. Filter by workbook, category or review status; inspect the original cells, correct mapped values with an evidence reference, and accept source data, reject it or mark a duplicate. Medical Board office access is enforced on every page and source download. Nursing Council staff do not inherit access.

Accepting source data creates a workforce listing held for independent registration verification. It does not create a doctor, approve an application or issue a licence. Exact duplicates cannot be accepted as a new record. Possible existing identities require manual reconciliation before any master-record change. There is no automatic destructive merge.

## Field mapping and cleansing

| Source fields | Stored fields / treatment |
|---|---|
| FIRST NAME, LAST NAME, NAME, DOB, gender, nationality, contacts | Typed identity/contact review fields; full names are not automatically split into surnames |
| PN, FULL, PROV, LICENSE, CERT, SPEC | Separate practitioner, full registration, provisional, licence, certificate and specialist fields |
| ARC, ARCH, MB REGO CARD | Archive reference only; never treated as proof of registration |
| Qualification, speciality, employer, professional/cadre | Qualification, specialty, employer and category; original cadre preserved for review |
| Receipt, payment date, amount | Separate payment evidence; payment never implies approval |
| Horizontal DATE / year / receipt blocks | Historical period observations linked to their source row |
| Remarks, extra/duplicate/unmapped columns | Original source cells retained; remarks mapped where recognized |

String identifiers preserve leading zeroes. Dates with ambiguous two-digit years, invalid dates/amounts, missing names, conflicting duplicate columns and formulas without cached values are flagged. The ATO, eye-care and EHO books contain partially identified rows, so source-row totals must not be reported as active workforce counts. Source workbook categories are provisional; mixed dental professions must be verified individually.

## Workflow implemented

Reference documents and photographs informed these routes; they were not treated as instructions to approve records or grant account access.

CHW new registration, overseas registration and annual renewal now route through:

Submitted ? Secretariat intake ? Evidence and Finance checks ? Registrar recommendation ? Board decision ? Certificate preparation ? Signature/issue record ? Collection or secure dispatch ? Acknowledgement and close.

The queue is `/workforce/medical-board/cases/`. Ten eligible pending applications were initialized. Evidence records require a verifier, source, method and reference. Decisions require approved policy references and independently verified practitioner identity. Changes to submissions reset earlier evidence/fee checks. Events record the acting account and references. Generic approval and certificate paths are blocked for managed cases.

## Configuration still required before final decisions

The three reference policies are deliberately unapproved. Confirm the official evidence checklists, fee schedule, decision delegation, signing authority, certificate format, validity/expiry and collection rules. An authorized administrator must configure those policy references and assign approved Medical Board operational accounts to the Secretariat, Finance, Registrar, Chair and Certificate Officer groups. Group creation does not grant anyone membership. Current office access rules require an eligible Medical Board operational account; generic cross-board finance reviewers are excluded.

Certificate steps currently record private document/signature evidence references. Generating approved certificate PDFs, cryptographic signing, school batch submissions, statutory reports and automated master-record reconciliation need their own confirmed rules and implementation. The workflow does not manufacture a signature or treat a scan as a digital signature.

## Verification

27 targeted tests passed, including parser mapping, duplicates, repeat imports, office separation, review acceptance holds, template rendering, stale case updates, workflow permissions, policy gates and existing Medical Board upload/review behavior. Django system checks passed. Real source data was imported only into the local database; it was not copied to public Docker UAT.
