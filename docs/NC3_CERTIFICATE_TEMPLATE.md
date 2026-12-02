# Private NC3 certificate template

The confirmed certificate background contains Council signature and seal artwork.
Provision the approved one-page PDF privately; it is not distributed in the public
source repository or container build context.

Set the Django setting `NC3_CERTIFICATE_TEMPLATE_PATH` to the approved file's
absolute path. The deployment environment variable of the same name is mapped
by the platform settings. Mount this file read-only for the application account;
keep it outside publicly served media/static directories and source control.
An unset path retains the existing local `apps/workforce/certificate_templates/`
default for installations where the approved background is already present.

The platform refuses certificate preparation/issuance if the required background
is unavailable, empty, unreadable or not a one-page PDF. Drafts retain the template
SHA-256 checksum; replacing the background invalidates a prepared draft and
requires fresh review before issuance. This does not bypass registrar authority,
approved application status, identity checks or explicit validity confirmation.
Already issued certificates remain archived documents and are not regenerated
with a replacement background.

The certificate tests create temporary synthetic PDF backgrounds without official
artwork, signatures or seals. A clean checkout can run those tests without access
to the privately approved template. Synthetic backgrounds are test fixtures and
must never be used to issue official certificates.
