# Nursing Council inbound email

The platform can route email sent to these Nursing Council addresses into each
authorised Nursing Council staff member's **Messages & Enquiries** inbox:

- `nursing_council@health.gov.pg`
- `pngnc2023@gmail.com`

The importer creates an auditable enquiry, saves permitted attachments, and
notifies scoped Nursing Council staff. It never changes a licence, record,
payment, or notification outcome automatically.

## One-time NDOH ICT setup

1. Run:

   ```powershell
   .\.venv\Scripts\python.exe manage.py bootstrap_nursing_inboxes
   ```

2. In the production secret manager/server environment, set:

   ```text
   NURSING_COUNCIL_IMAP_PASSWORD=<official mailbox password or app secret>
   PNGNC2023_GMAIL_APP_PASSWORD=<Google app password>
   ```

   Gmail must use an app password (with two-step verification) or an approved
   OAuth integration. Do not put either password in `.env` on a shared PC, in
   a database field, screenshot, or source control.

3. In Django Admin, open **Inbound email mailboxes**, verify the IMAP host and
   username, then activate one inbox at a time for a controlled test.

4. Send a test email with a PDF attachment. Run:

   ```powershell
   .\.venv\Scripts\python.exe manage.py sync_regulatory_inbox --mailbox nursing_council@health.gov.pg
   ```

5. Verify that authorised Nursing Council staff can see it under
   **Messages & Enquiries**, while Medical Board staff cannot. Then enable the
   scheduled `sync_inbound_regulatory_email` task every 5–10 minutes.

## Operating rule

Staff review and reply through the platform mailbox. Any decision affecting a
licence, record, payment, document, or notification still follows the existing
permission-scoped staff workflow and audit trail.
