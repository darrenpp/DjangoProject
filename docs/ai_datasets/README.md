# Nursing Council Agentic Dataset v1.0.0

This is a **de-identified synthetic dataset** of 1,100 Nursing Council agent tasks. It supports safe agent orchestration, evaluation, and RAG/evaluation design; it is **not** an approved policy source and is not ready for fine-tuning until Nursing Council reviewers approve the relevant answers and source references.

## Safety contract

- Tasks are read-only or draft-only.
- The agent cannot change a licence, record, payment, document, notification, or audit history.
- Every draft requires an authorised Nursing Council staff decision in the official workflow.
- No real applicant names, contact details, IDs, payments, or documents are included.

## Files

- `nursing_council_agentic_dataset_v1.jsonl`: one task scenario per line.
- `nursing_council_agentic_tool_policy_v1.json`: permitted tools and forbidden actions.
- `nursing_council_agentic_dataset_v1_manifest.json`: counts, checksum, and review requirements.

## Category coverage

| Category | Cases |
| --- | ---: |
| `atp_collection_register` | 40 |
| `atp_renewal` | 120 |
| `data_quality` | 150 |
| `documents_and_evidence` | 80 |
| `full_licence_to_atp` | 150 |
| `payments_and_receipts` | 100 |
| `provisional_to_full_licence` | 150 |
| `record_lookup` | 100 |
| `reference_normalisation` | 50 |
| `reporting` | 80 |
| `task_routing` | 80 |

## Review before deployment

1. Link each task category to the current approved Nursing Council policy, fee schedule, form, or workflow.
2. Have a registrar and relevant reviewer approve the role scope, tool permissions, and expected output.
3. Test the agent in draft-only mode against a non-production copy of the registry.
4. Keep staff approval and immutable audit logging enabled in production.

Dataset SHA-256: `92bce8a79fa8f258493eb8fcab12867e20f945fdc74e1ced1a3ba0609ab81f3c`
Generated: `2026-08-06`
