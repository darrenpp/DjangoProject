# Graduand licensing portal

The home page has both Graduand Portal and Secure Correspondence entries. The
graduand entry opens `/accounts/graduand/login/`, accepts active graduand-role
accounts only, and routes them to `/workforce/graduand/licensing/`.

The workspace offers exactly two application actions: NC1 provisional licence
and NC2 full licence. It lists only those applications submitted by the signed-in
account. Existing Council evidence, assessment, identity checks and licence
approval requirements still apply; account creation is not verification of
qualification or entitlement to a licence.

Dedicated signup at `/accounts/register/graduand/` restricts the role to graduand
and uses Nursing Council cadre options. Other roles, including student-role
legacy accounts, cannot use this dedicated workspace without an authorised
account-role review. No existing users or records are changed automatically.

The shared public registration view also restricts authenticated graduand-role
accounts to NC1 and NC2, on GET and POST and through legacy form URLs. General
form-picker requests return to the scoped graduand workspace. Staff and other
applicant portals keep their existing permissions. The existing application
submission and review services remain in use.
