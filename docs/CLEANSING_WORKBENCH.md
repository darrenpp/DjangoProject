# Local AI Cleansing Workbench

Implemented for the local Nursing Council and Medical Board platform on
29 November 2026. Initial source scans generate review proposals; they do not
change source data, merge masters, approve applications or issue licences.

## Open and use

Use **AI Cleansing Workbench** in the office scope buttons, **NC/MB AI Cleansing**
in the sidebar, or **Local AI Cleansing Workbench** in Data Visualization.

- `/dashboard/cleansing/?scope=nursing`
- `/dashboard/cleansing/?scope=medical`

Read access is office-scoped. Only approved operational staff can start scans,
cancel scans, propose evidenced corrections or record review decisions.
Administrators can select either office, but records remain partitioned.

Start with **Repeated normalization rules** to review common mappings in batches
of up to 50 displayed records. Every before/after value and source reference is
available. The signed selection is bound to the officer, office and proposal IDs
and expires after 30 minutes. Each source is locked and fingerprinted before it
can be changed. Stale records are skipped instead of overwritten.

For individual investigations, filter by agent, source dataset, status or an
office-only search. Open a proposal to inspect the source and paired records.
Provide an independent evidence/decision reference and confirmation before
accepting a correction or source relationship. Reject or request information when
the evidence is insufficient. Conflicting identity evidence cannot be confirmed.

## Local agents

| Agent | Function |
| --- | --- |
| Data profiler | Missing names/identifiers, missing captured demographics, invalid/future DOBs, event-before-birth and cycle-before-birth checks, email validation |
| Reference standardizer | Exact configured province/cadre/facility/institution aliases and explicit recorded M/F codes; no fuzzy automatic correction |
| Duplicate investigator | Candidate shared identifiers or exact recorded name plus DOB; explicit conflicts; retained workbook-version comparison |
| Source evidence | Locate literal values in retained cells or locally extracted private documents; never infer missing gender/DOB from names |
| Renewal reconciliation | Candidate recurring ATP history using shared identifiers and different recorded years; transactions remain separate |
| Quality reporting | Scan summaries, open/information/stale states, actual correction packages, active source links and issues resolved by deterministic recheck |
| Local model advisory | Explain up to three flagged examples per requested scan; no mutation contract or identity verdict |

Identifier blocking does not use receipt numbers, archive references or generic
FULL/PROV/NC1 labels as proof of identity. Similarity is used to flag conflicts,
not as calibrated probability. Candidate links require independent evidence.
Confirmed source relationships do not update the legal registry or the separate
verified analytics identity table.

Nursing source datasets include operational imports, both retained lifecycle
versions, source review, screening, archive references and version metadata.
Medical source datasets include Medical Board operational imports, typed source
review and archive references. Unassigned/cross-office archive records are not
silently attributed to an office.

## Source evidence and OCR

Upload PDF, JPEG or PNG evidence, at most 10 MB, from an individual proposal.
Files use private evidence storage; there is no public file URL. Download checks
office access and records an audit event. A SHA256 is retained for each upload.

Text-layer PDFs are read locally. Image/scanned pages use the installed English
EasyOCR weights on CPU, with downloads disabled. Images are bounded and resized;
at most the first three PDF pages are extracted. Supply the relevant pages
separately when more pages are needed. Incomplete extraction is labelled and
does not invent text or values. The original file remains available for manual
review. Extracted text is untrusted evidence, not instructions for an agent.

To propose a field correction from an upload, select an allowed field, extracted
page and literal value present on that page. The proposal still requires officer
review. Date values must be unambiguous ISO dates in this route. No guessed date
formats or name-based demographic inference are accepted.

## Applying, reversing and measuring

Allowed fields are deliberately narrow: source demographics, geographic and
reference labels, and selected staged contact/qualification fields. Names,
registration numbers, licence/approval statuses, archive/deceased flags and
record classifications cannot be changed through the cleansing API.

Accepting a correction preserves original source cells and writes typed field
changes plus before/after fingerprints, actor, evidence reference and timestamps.
Legacy Nursing Council grouped panels and report freshness are refreshed after
lifecycle corrections. Existing saved analytics snapshots remain unchanged.

Reverse an accepted change with a reason. Automatic reversal is blocked if the
record changed subsequently. Source-link reversal is also recorded. These are
audited corrections, not deletions of the original history.

An issue or model advisory cannot be accepted as a correction. Use **Recheck
original findings** after correcting the evidence. An issue is counted as resolved
only when deterministic checks no longer find its original defects. Rejected,
stale or superseded proposals are not counted as fixes. The headline accepted
correction count measures correction packages; a package may contain several
field changes.

## Runtime and execution

The workbench uses a dedicated loopback-only Ollama client:

```text
CLEANSING_LOCAL_AI_ENABLED=true
CLEANSING_OLLAMA_URL=http://127.0.0.1:11434
CLEANSING_OLLAMA_MODEL=qwen2.5:0.5b
```

The model receives finding codes only, not names, identifier numbers, dates of
birth, scanned document text or database credentials. Its schema contains only
an advisory summary. No tool calls, SQL or write interface are exposed. Redirects
and proxy forwarding are disabled, non-loopback endpoints are rejected, and no
cloud fallback is attempted. Local model failure leaves deterministic checks
available. Provider/model information is recorded; later runs also retain the
weights digest when reported by the runtime.

Web scans run in a hidden local Python worker. One queued/running scan per office
is permitted. Cancel requests are checked between bounded work chunks. Scans
requested by accounts that lose operational access are stopped. Initial CLI
scans are recorded as system-generated scans with no staff impersonation.

Run a source scan manually from the project environment:

```powershell
.venv/Scripts/python.exe manage.py run_cleansing_workbench --scope nursing --dataset all --limit 250000 --use-model
.venv/Scripts/python.exe manage.py run_cleansing_workbench --scope medical --dataset all --limit 250000 --use-model
```

Choose a smaller dataset or scan size for targeted checks. Limits and coverage
are reported; a capped scan does not establish that all later rows were checked.
Same-version repeated findings are deduplicated by source fingerprint, rule,
patch and evidence. Different rule/source versions can produce new proposals.
No recurring cleansing schedule or automatic acceptance has been enabled.

## Initial validation and scans

- Pre-change PostgreSQL checkpoint:
  `backups/cleansing-prechange-20261129.dump`, archive listing verified.
- Nursing source scan: 103,987 observations/metadata rows, including both lifecycle
  versions; additional Nursing archive scan: 12,599 references.
- Medical source scan: 106,526 observations; additional Medical archive scan:
  6,770 references.
- Source-version comparison confirms the two retained Nursing lifecycle versions
  have equal substantive normalized fact sets. They remain separate history.
- Local Ollama produced valid advisory output in actual runtime checks. Local OCR
  recognized a synthetic birth-date image using already installed weights.
- Initial scan execution applied zero source corrections and confirmed zero
  relationships automatically. All candidates remain for officer review.

Proposal counts exceed scanned records because a row can have several findings,
annual transactions repeat people, and both retained source versions are checked.
Use the grouped normalization review first; do not interpret proposal counts as
unique people or as the number of confirmed incorrect records.
