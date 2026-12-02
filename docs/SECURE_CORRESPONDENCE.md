# NDOH Secure Correspondence pilot

The dedicated workspace is `/correspondence/`. It uses local React assets, existing NDOH accounts and mandatory session MFA. Only active correspondence members see its navigation link. Membership is separate from all regulatory, procurement and ministerial roles; even a superuser needs explicit membership and note assignment to read a note through the workspace.

## Provision and operate

1. Run `python manage.py migrate` in the target deployment after the normal database backup and release checks. This change does not migrate or seed a live database automatically.
2. Configure a managed Vault Transit key and a mounted least-privilege Vault token. Set `CORRESPONDENCE_VAULT_URL` to an HTTPS Vault address, `CORRESPONDENCE_VAULT_KEY` to its key name and `CORRESPONDENCE_VAULT_TOKEN_FILE` to the mounted token file. The provider is `apps.correspondence.providers.VaultTransitProvider`. A platform-specific provider may implement `encrypt(data, context=...)` and `decrypt(data, context=...)`; it must authenticate the context, use managed wrapping keys and retain key-version identifiers. There is no development plaintext fallback.
3. Through Django admin, provision **Correspondence memberships**: registry, officer or signatory. Provision only department-approved signing certificates under **Signing certificates**, mapped to the authorised signatory account. Do not upload private keys. Certificate provisioning and revocation are administrative trust decisions, recorded by Django admin's change log.
4. Require HTTPS in deployment, secure cookies, approved MFA delivery, and trusted proxy configuration. Correspondence rejects HTTP when DEBUG is false. MFA is mandatory for all correspondence members regardless of the broad staff-MFA setting. The workspace keeps plaintext in browser memory only; it has no third-party scripts or offline cache.
5. Registry assigns a neutral reference, sensitivity, reviewer, independent approver, assigned staff and authorised internal recipients. Subjects, text, attachment names and bytes are encrypted together in a versioned database package. Neither drafts nor their attachments are public media files. The attachment limit is 20 files / 10 MB combined, with the platform's normal HTTP upload limits also applying.
6. Open and review the current package, submit, complete review and approve the exact version. Edits produce a new immutable-by-workflow package and reset approval. A stale approval request is rejected. Released packages cannot be edited. Prior packages remain retained.
7. Dispatch to active internal members, acknowledge once per recipient, then archive after all recipients acknowledge. Opening a document is audited separately from acknowledgement. A generic platform notification contains only an instruction to sign in to the workspace, never the reference, subject, content or attachments. No ordinary-email document delivery is implemented. Correspondence models are excluded from the platform's general record/search registry.

## Certificate signatures

Approval authorises release; it is not a digital signature. Signature-required packages pause after approval until an assigned signatory uploads a detached signature created outside NDOH using the private key for their provisioned certificate. The signing manifest is the exact downloaded UTF-8 JSON bytes binding note UUID, version and SHA-256 of the canonical package. Supported algorithms are RSA-PSS/SHA-256 (MGF1 SHA-256, salt length 32, RSA >= 2048 bits) and ECDSA/SHA-256 (EC >= 256 bits). Certificates must be current and permit digital signatures. The server verifies the signature before recording it; inactive certificates prevent subsequent dispatch.

Recipients can download a verification bundle containing subject, body, base64 attachments, manifest, detached signature and public certificate. Verify the package hash using Python `json.dumps({k: bundle[k] for k in ('subject','body','attachments')}, sort_keys=True, separators=(',', ':')).encode()`; compare its SHA-256 to the parsed manifest's `sha256`. Verify the signature over `bundle['manifest'].encode()` with the included certificate and the stated algorithm. Independently confirm the certificate fingerprint and signatory authorisation with the sending department. `python tools/verify_correspondence_bundle.py bundle.json --fingerprint APPROVED_SHA256` performs these cryptographic checks offline.

This is a detached package signature, not a PDF/PAdES signature. Private-key/HSM integration, automatic CA revocation checking, trusted timestamps and long-term signature validation are not provided. Certificate trust is explicitly pinned through agency provisioning and revocation; agency administrators must maintain those approvals. Do not treat a name or a certificate included in a download as sufficient independent trust.

## Encrypted backup and recovery

Run `python manage.py backup_correspondence /private-backups/correspondence.enc` while correspondence writes are quiesced. It creates a managed-key encrypted snapshot of memberships, notes, packages, receipts, audit events, certificates and signatures, without writing a plaintext staging file. It refuses to overwrite files or write under served media/static paths. This is a module snapshot, not a full account/database recovery solution. Retain matching account records, all required managed-key versions, and separately backed-up Vault recovery material. Restore-test on an isolated deployment with matching account IDs: decrypt using context `ndoh-correspondence-backup-v1` and load the Django serialized JSON into an empty correspondence schema. Handle the decrypted fixture in a protected temporary environment and remove it after verification.

Existing whole-platform backups are unchanged: package content remains ciphertext in database dumps, but reference, routing, users and audit metadata still require encrypted database volumes and encrypted backup destinations. Configure infrastructure encryption and access policies for the entire platform backup chain before using real restricted material. The application cannot establish those storage policies without deployment credentials.

The application audit trail is append-only through its exposed workflows, with actor, action, version, hash and timestamp. Database administrators retain database-level access; this is not a WORM/tamper-evident audit store. Apply database restrictions and export audit records to the agency's protected logging/retention system where required. Retention/deletion policy and malware scanning of uploaded attachments remain deployment decisions; attachments are downloaded as binary data and are never rendered inline by this module.

## External dispatch gate

External diplomatic dispatch is blocked in code, including for diplomatic and briefing record kinds. The pilot creates departmental notes only. Before enabling an external channel, agree with the receiving office on encrypted transport, MFA/recipient identities, accepted signature format and certificates, signatory authority, acknowledgements, revocation handling and retention. Implement and test that adapter in a separate release. No delivery channel is implied by a recipient email address.

## Internal pilot account provisioning

`python manage.py create_correspondence_test_accounts --email APPROVED_TEST_INBOX`
creates separate registry, reviewer, approver and recipient accounts with random
passwords, base viewer permissions and explicit correspondence memberships. It
prints newly created credentials once and refuses to reset/elevate existing
accounts. Use a distinct `--prefix` for another pilot. Without `--email`, reserved
`example.invalid` inboxes are used only with console/file email in local testing;
SMTP verification cannot reach those addresses. MFA remains mandatory. Replace
the inboxes with approved addresses before a real-mail pilot. Disable pilot
accounts and their memberships after testing. The command does not configure
managed encryption or create signing certificates.

## Dedicated sign-in

Open `/correspondence/sign-in/` for correspondence accounts. Regulatory staff
sign-in intentionally does not accept the pilot's base viewer accounts. The
dedicated page checks active membership, password and applicable staff approvals,
then requires verification before opening the workspace. Anonymous workspace
requests go to this page; API access remains denied without authentication.
Sign-in uses CSRF protection and the existing authentication rate limiter.
Desktop version 1.1.1 opens the dedicated sign-in directly.

## Portal and customised workspace ? 14 November 2026

The home-page Graduand card is replaced by a Secure Correspondence card linked
to its dedicated sign-in. The correspondence workspace uses locally bundled
Bootstrap/AdminLTE with a custom navy/teal design, responsive navigation, React
registry/inbox/compose/archive controls, reference-only filtering, stage badges,
version routing, receipt/audit tables, and protected document downloads. Missing
managed-key configuration is shown explicitly and disables draft submission.
Expired access clears displayed data and links back to the dedicated sign-in;
interrupted saves retain unsent values in the currently open form.

Validation: 31 backend tests passed. Synthetic React tests passed for registration,
review, inbox separation, interrupted-save retention and expired-session clearing.
Live desktop and 390px phone layouts passed with all external browser hosts
blocked, including portal entry, sign-in, controlled-LAN test verification and
workspace loading. No external requests or JavaScript errors were observed.
This validates the tested screens, not every production workflow or offline MFA.
See `LAN_OUTAGE_CONTINUITY.md` for outage scope and dependency requirements.
