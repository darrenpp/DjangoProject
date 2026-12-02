from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from datetime import date
import django
from pathlib import Path

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.core.cache import caches

from apps.dashboard.access import can_manage_regulatory_operations, is_medical_board_staff
from apps.documents.models import DocumentFolder
from apps.mobile_intake.models import MobileFormSchema
from apps.workforce.models import (
    ApplicationPathway,
    DynamicFormDefinition,
    FeeSchedule,
    MissingDataReview,
    PracticingLicenseRecord,
    RegulatoryBody,
)
from apps.workforce.services.medical_board_workflows import (
    FORM_DEFINITIONS as MEDICAL_BOARD_FORM_DEFINITIONS,
    MEDICAL_BOARD_CODE,
)


class Command(BaseCommand):
    help = "Check launch-critical production readiness settings and platform bootstrap state."

    def add_arguments(self, parser):
        parser.add_argument("--no-fail", action="store_true", help="Print blockers without returning a command failure.")
        parser.add_argument(
            "--scope",
            choices=("all", "medical"),
            default="all",
            help="Check all platform bootstrap state (default) or Medical Board-specific release controls.",
        )

    def handle(self, *args, **options):
        blockers = []
        warnings = []

        def require(condition, message):
            if not condition:
                blockers.append(message)

        def warn(condition, message):
            if not condition:
                warnings.append(message)

        require(settings.DEBUG is False, "DEBUG must be False.")
        require(bool(settings.ALLOWED_HOSTS), "ALLOWED_HOSTS must be configured.")
        require('*' not in settings.ALLOWED_HOSTS, "ALLOWED_HOSTS must not contain a wildcard.")
        require(django.VERSION[:2] >= (5, 2), "Upgrade unsupported Django 5.1 to a supported security-patched release.")
        require(not getattr(settings, 'STAFF_MFA_LOCAL_LAN_CODE_DISPLAY', False), "In-browser MFA code display must be disabled in production.")
        require({'admin', 'registrar', 'reviewer'}.issubset(getattr(settings, 'STAFF_MFA_ROLES', ())), "Staff MFA must cover admin, registrar and reviewer roles.")
        require(getattr(settings, "USE_HTTPS", False), "USE_HTTPS must be True.")
        require(settings.SESSION_COOKIE_SECURE, "SESSION_COOKIE_SECURE must be True.")
        require(settings.CSRF_COOKIE_SECURE, "CSRF_COOKIE_SECURE must be True.")
        require(settings.SECURE_SSL_REDIRECT, "SECURE_SSL_REDIRECT must be True.")
        require(settings.SECURE_HSTS_SECONDS >= 31536000, "SECURE_HSTS_SECONDS must be at least 31536000.")
        require(settings.SECURE_HSTS_INCLUDE_SUBDOMAINS, "SECURE_HSTS_INCLUDE_SUBDOMAINS must be True.")
        require(settings.SECURE_HSTS_PRELOAD, "SECURE_HSTS_PRELOAD must be True.")
        require(getattr(settings, "REQUIRE_STAFF_MFA", False), "REQUIRE_STAFF_MFA must be enabled.")
        require(getattr(settings, 'AUTH_RATE_LIMIT_ENABLED', False), "Authentication rate limiting must be enabled.")
        require(bool(getattr(settings, 'CACHE_URL', '')), "A shared Redis CACHE_URL must be configured for authentication rate limiting.")
        if getattr(settings, 'CACHE_URL', ''):
            try:
                caches['authentication'].get('production-readiness-connectivity-check')
            except Exception:
                blockers.append('The shared authentication rate-limit cache is unavailable.')
        require(len(settings.SECRET_KEY) >= 50, "SECRET_KEY must be a strong configured secret.")

        db_configured = bool(settings.DATABASES.get("default", {}).get("ENGINE")) and "sqlite" not in settings.DATABASES["default"]["ENGINE"]
        require(db_configured, "Production database must be configured and must not be SQLite.")
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
            executor = MigrationExecutor(connection)
            require(not executor.migration_plan(executor.loader.graph.leaf_nodes()), "Database migrations must be fully applied.")
        except Exception as exc:
            blockers.append(f"Database connectivity failed: {exc}")

        require(settings.EMAIL_BACKEND not in {
            'django.core.mail.backends.console.EmailBackend', 'django.core.mail.backends.locmem.EmailBackend',
            'django.core.mail.backends.dummy.EmailBackend', 'django.core.mail.backends.filebased.EmailBackend',
        }, "Production email backend must deliver real email.")
        require(bool(getattr(settings, "EMAIL_HOST", "")), "EMAIL_HOST must be configured.")
        require(bool(getattr(settings, "MEDIA_ROOT", "")), "MEDIA_ROOT/media storage must be configured.")
        backup_root = getattr(settings, 'BACKUP_ROOT', '')
        require(bool(backup_root), "BACKUP_ROOT must be configured.")
        if backup_root:
            require(Path(backup_root).is_dir(), "BACKUP_ROOT must exist.")
            warn(any(Path(backup_root).glob('platform-*/manifest.json')), "No completed platform backup manifest was found; run backup_platform and perform a restore drill.")

        User = get_user_model()
        require(User.objects.filter(role="admin", is_superuser=True, is_active=True).exists(), "At least one active System Admin superuser is required.")
        require(
            User.objects.filter(
                role="registrar",
                is_active=True,
                role_approved=True,
                system_admin_approved=True,
            ).exists(),
            "At least one Registrar with registrar and System Admin approval is required.",
        )
        warn(not User.objects.filter(password__icontains="pbkdf2_sha256$").filter(username__icontains="test").exists(), "Review and change any remaining test accounts/passwords.")

        require(DocumentFolder.objects.exists(), "Document repository folders must be bootstrapped.")
        require(RegulatoryBody.objects.filter(is_active=True).exists(), "Regulatory bodies must be bootstrapped.")
        require(ApplicationPathway.objects.filter(active=True).exists(), "Workflow/application pathways must be bootstrapped.")
        require(MobileFormSchema.objects.filter(is_enabled=True).exists(), "Mobile intake form schemas must be bootstrapped.")

        if options["scope"] == "medical":
            self._check_medical_board_scope(require, warn)

        warn(False, "Pending external launch gates: NDOH ICT hosting, domain/HTTPS, production email test, restore drill, vulnerability scan, penetration test, UAT sign-off, staff training, support owner.")

        if blockers:
            self.stdout.write(self.style.ERROR("Production readiness blockers:"))
            for blocker in blockers:
                self.stdout.write(f" - {blocker}")
        else:
            self.stdout.write(self.style.SUCCESS("No critical production readiness blockers found."))

        if warnings:
            self.stdout.write(self.style.WARNING("Warnings and launch gates:"))
            for warning in warnings:
                self.stdout.write(f" - {warning}")

        if blockers and not options["no_fail"]:
            raise CommandError("Production readiness check failed.")

    def _check_medical_board_scope(self, require, warn):
        """Add non-negotiable Medical Board release controls.

        This does not alter records. It makes each operational dependency and
        legacy-data risk visible before public access is enabled.
        """
        body = RegulatoryBody.objects.filter(code=MEDICAL_BOARD_CODE, is_active=True).first()
        require(body is not None, "Medical Board regulatory-body configuration must be active.")
        require(
            DocumentFolder.objects.filter(office_scope="medical", is_active=True).exists(),
            "Medical Board document repository folders must be active.",
        )
        expected_mobile = {code for code, _name, _pathway in MEDICAL_BOARD_FORM_DEFINITIONS}
        enabled_mobile = set(MobileFormSchema.objects.filter(office_scope='medical', is_enabled=True).values_list('form_code', flat=True))
        require(expected_mobile.issubset(enabled_mobile),
                'Approved Medical Board mobile form schemas missing or disabled: ' + ', '.join(sorted(expected_mobile - enabled_mobile)) + '.')

        if body is None:
            return

        pathways = ApplicationPathway.objects.filter(regulatory_body=body, active=True)
        definitions = DynamicFormDefinition.objects.filter(regulatory_body=body, active=True, version="2026.1")
        expected_form_codes = {form_code for form_code, _form_name, _pathway_code in MEDICAL_BOARD_FORM_DEFINITIONS}
        configured_form_codes = set(definitions.values_list("form_code", flat=True))
        require(
            expected_form_codes.issubset(configured_form_codes),
            "Medical Board governed form definitions are incomplete.",
        )
        require(
            pathways.count() >= len(MEDICAL_BOARD_FORM_DEFINITIONS),
            "Medical Board governed application pathways are incomplete.",
        )

        payment_pathways = pathways.filter(requires_payment=True)
        missing_fee_rules = [
            pathway.pathway_code
            for pathway in payment_pathways
            if not pathway.fee_rule_code
            or not FeeSchedule.objects.filter(
                regulatory_body=body,
                fee_rule_code=pathway.fee_rule_code,
                active=True,
            ).exists()
        ]
        require(
            not missing_fee_rules,
            "Medical Board fee schedules need formal approval and entry for: " + ", ".join(missing_fee_rules) + ".",
        )

        User = get_user_model()
        scoped_staff = User.objects.filter(
            role__in=("admin", "registrar", "reviewer"),
            is_active=True,
        )
        require(
            any(
                is_medical_board_staff(user) and can_manage_regulatory_operations(user)
                for user in scoped_staff.iterator()
            ),
            "At least one active, approved Medical Board registrar or reviewer is required.",
        )

        open_missing = MissingDataReview.objects.filter(
            content_type__model__in=("medicaldoctor", "communityhealthworker"),
        ).exclude(status="resolved")
        high_missing = open_missing.filter(severity="high").count()
        require(
            high_missing == 0,
            f"Medical Board has {high_missing} unresolved high-severity source-data reviews.",
        )
        source_evidence_missing = open_missing.filter(source_label="").count()
        require(
            source_evidence_missing == 0,
            f"Medical Board has {source_evidence_missing} open records without a source-evidence label.",
        )
        old_dates = PracticingLicenseRecord.objects.filter(
            target_model__in=("medicaldoctor", "communityhealthworker"),
            issued_date__lt=date(2000, 1, 1),
        ).count()
        require(
            old_dates == 0,
            f"Medical Board has {old_dates} imported issued dates before 2000 that require source verification.",
        )
        warn(
            False,
            "Medical Board release also needs signed fee-schedule approval, data-quality remediation/archival evidence, UAT, restore drill, security testing, and NDOH ICT go-live approval.",
        )
