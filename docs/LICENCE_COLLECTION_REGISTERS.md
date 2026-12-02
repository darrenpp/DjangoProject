# Nursing Council collection registers

The Nursing Council menu and the ATP page link to separate Full, Provisional,
Overseas and Temporary Licence Collection Registers. Each has independent yearly
numbering, search, editing, print-all matching entries and audit events.

Record an already-issued certificate using the applicant, certificate number,
organisation/employment address, submission/screening dates where known, collector,
contact details, signature references and collection date. Signed pages may be
uploaded as evidence. The confirmation records the officer's attestation of prior
issuance; it does not approve, issue or renew a licence.

Linking an existing Nursing Council record is optional for historical paper-issued
certificates. Full record selection excludes unapproved full-licence applications.
Overseas selection requires an explicitly overseas applicant type. Overseas and
Temporary remain separate books; the paper heading "Overseas Temporary" is not used
to infer a person's category. Staff choose the appropriate book.

Certificate numbers are normalised to uppercase. A certificate can appear only
once per register/year. Corrections retain the entry's original register/year and
number. Collection dates cannot be future dates or precede submission/screening.

Signed pages are stored outside public media in `private_collections`, adjacent to
MEDIA_ROOT, or PRIVATE_COLLECTION_ROOT when configured. Downloads require Nursing
Council staff access. Platform backups include these files as
`private_collections.zip` when the directory exists. Restore this archive to the
private collection root, never to a publicly served folder.

The supplied photographs were used as layout references. No handwritten records
were transcribed or imported automatically.
