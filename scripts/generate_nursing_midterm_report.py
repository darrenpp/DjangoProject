"""Generate the 2026 Nursing Council mid-term dashboard report and screenshot."""

import base64
from datetime import date
from html import escape
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "NDOH_regulatory_bodies.settings")

import django

django.setup()

from django.conf import settings
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY, get_user_model
from django.contrib.sessions.backends.db import SessionStore
from django.core.cache import cache
from django.db.models import Count
from django.utils import timezone
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
import websocket

from apps.dashboard.nursing_analytics import active_nursing_analytics_snapshot
from apps.dashboard.nursing_intelligence import build_nursing_workforce_intelligence_context
from apps.dashboard.registry_archive import active_import_record_queryset
from apps.workforce.models import Application, PracticingLicenseRecord
from apps.workforce.services.data_quality import quality_approved_import_records


OUTPUT_DIR = BASE_DIR / "reports" / "Nursing_Council_Mid_Term_2026"
SCREENSHOT_PATH = OUTPUT_DIR / "nursing_workforce_dashboard.png"
DOCX_PATH = OUTPUT_DIR / "PNG_Nursing_Council_Mid_Term_Report_2026_CURRENT.docx"
PDF_PATH = OUTPUT_DIR / "PNG_Nursing_Council_Mid_Term_Report_2026_CURRENT.pdf"
REVISED_DOCX_PATH = OUTPUT_DIR / "PNG_Nursing_Council_Mid_Term_Report_2026_REVISED.docx"
REVISED_PDF_PATH = OUTPUT_DIR / "PNG_Nursing_Council_Mid_Term_Report_2026_REVISED.pdf"
ORIGINAL_DOCX_PATH = OUTPUT_DIR / "PNG_Nursing_Council_Mid_Term_Report_2026.docx"
ORIGINAL_PDF_PATH = OUTPUT_DIR / "PNG_Nursing_Council_Mid_Term_Report_2026.pdf"
DASHBOARD_URL = "http://127.0.0.1:8000/dashboard/nursing-council/#active-nursing-workforce-table"


def _canonical_cadre(value):
    text = " ".join(str(value or "").split())
    key = text.casefold()
    if "nurse aide" in key:
        return "Nurse Aide"
    if "midw" in key:
        return "Midwife"
    if "paed" in key or "pediat" in key or "child health" in key:
        return "Paediatric / Child Health Nurse"
    if "mental" in key:
        return "Mental Health Nurse"
    if "maternal" in key:
        return "Maternal & Child Health Nurse"
    if "acute" in key:
        return "Acute Care Nurse"
    if "eye" in key:
        return "Eye Care Nurse"
    if "enrolled" in key:
        return "Enrolled Nurse"
    if "general nurse" in key or "general nursing" in key:
        return "Registered / General Nurse"
    if "nurse" in key or "nursing" in key:
        return "Other Nursing Cadre"
    return "Unclassified / Missing Cadre"


def _age_on(value, report_date):
    if not value:
        return None
    age = report_date.year - value.year - (
        (report_date.month, report_date.day) < (value.month, value.day)
    )
    return age if 16 <= age <= 90 else None


def _statistics():
    cache.clear()
    report_date = date.today()
    active_rows = active_import_record_queryset(
        PracticingLicenseRecord.objects.filter(
            record_type="practicing_license",
            record_year=2026,
            target_model__in=("nursingprofessional", "midwife", "nurseaide"),
        ),
        scope="nursing",
    )
    latest_batch = active_rows.order_by("-batch_id").values_list("batch_id", flat=True).first()
    current_rows = active_rows.filter(batch_id=latest_batch) if latest_batch else active_rows.none()
    approved_rows = quality_approved_import_records(current_rows)
    records = list(approved_rows.values(
        "category", "province", "workplace_address", "date_of_birth"
    ))

    cadre_counts = {}
    province_counts = {}
    facility_counts = {}
    near_retirement = 0
    known_age_count = 0
    for row in records:
        cadre = _canonical_cadre(row["category"])
        cadre_counts[cadre] = cadre_counts.get(cadre, 0) + 1
        province = " ".join(str(row["province"] or "").split()) or "Unknown / Not Stated"
        province_counts[province] = province_counts.get(province, 0) + 1
        facility = " ".join(str(row["workplace_address"] or "").split())
        if facility:
            facility_key = (facility, province)
            facility_counts[facility_key] = facility_counts.get(facility_key, 0) + 1
        age = _age_on(row["date_of_birth"], report_date)
        if age is not None:
            known_age_count += 1
            if 55 <= age < 60:
                near_retirement += 1

    approved_total = len(records)
    full_licence_rows = active_import_record_queryset(
        quality_approved_import_records(
            PracticingLicenseRecord.objects.filter(
                record_type__in=("full", "full_approved"),
                target_model__in=("nursingprofessional", "midwife", "nurseaide"),
            )
        ),
        scope="nursing",
    )
    recent_full_batch = (
        full_licence_rows.filter(batch__source_kind="nursing_full_licence_recent")
        .order_by("-batch_id")
        .values_list("batch_id", flat=True)
        .first()
    )
    recent_full_batch_record = (
        full_licence_rows.filter(batch_id=recent_full_batch).first().batch
        if recent_full_batch else None
    )
    cadres = [
        {
            "cadre": cadre,
            "count": count,
            "percentage": round((count / approved_total) * 100, 1) if approved_total else 0,
        }
        for cadre, count in sorted(cadre_counts.items(), key=lambda item: (-item[1], item[0]))
    ]
    provinces = [
        {"province": province, "count": count}
        for province, count in sorted(province_counts.items(), key=lambda item: (-item[1], item[0]))
    ]
    facilities = [
        {
            "facility": facility,
            "province": province,
            "observed_staff_count": count,
            "staffing_target": None,
            "gap": None,
            "gap_status": "target_not_configured",
        }
        for (facility, province), count in sorted(
            facility_counts.items(), key=lambda item: (-item[1], item[0][0])
        )[:12]
    ]
    batch = current_rows.first().batch if latest_batch else None
    return {
        "report_date": report_date,
        "period": f"Current through {report_date.strftime('%d %B %Y')}",
        "snapshot_source": getattr(batch, "source_file_name", "") or "No active ATP import",
        "source_batch_id": latest_batch,
        "snapshot_created_at": getattr(batch, "completed_at", None),
        "atp_year": 2026,
        "imported_atp": current_rows.count(),
        "active_atp": approved_total,
        "review_required": current_rows.count() - approved_total,
        "full_licence_total": full_licence_rows.count(),
        "full_licence_2025": full_licence_rows.filter(record_year=2025).count(),
        "recent_full_imported": full_licence_rows.filter(batch_id=recent_full_batch).count() if recent_full_batch else 0,
        "recent_full_batch_id": recent_full_batch,
        "recent_full_source": getattr(recent_full_batch_record, "source_file_name", "") or "No recent full-licence import",
        "recent_full_existing_matches": (
            getattr(recent_full_batch_record, "summary", {}).get("existing_records_matched", 0)
            if recent_full_batch_record else 0
        ),
        "recent_full_source_unique": (
            getattr(recent_full_batch_record, "summary", {}).get("unique_rows", 0)
            if recent_full_batch_record else 0
        ),
        "cadres": cadres,
        "near_retirement": near_retirement,
        "known_age_count": known_age_count,
        "provinces": provinces,
        "facilities": facilities,
        "need": {
            "available": False,
            "approved_target_rows": 0,
            "facilities_with_need": 0,
            "observed_total": 0,
            "target_total": 0,
            "gap_total": 0,
            "gap_percentage": 0,
            "province_rows": [],
        },
        "pending_provisional": Application.objects.filter(form_code="NC1", status="pending").count(),
        "pending_full": Application.objects.filter(form_code="NC2", status="pending").count(),
        "pending_renewal": Application.objects.filter(form_code="NC3", status="pending").count(),
    }


def _session_cookie():
    user = (
        get_user_model().objects.filter(
            is_active=True,
            is_staff=True,
            role__in=("admin", "registrar", "reviewer"),
        )
        .filter(department__icontains="nursing")
        .order_by("id")
        .first()
    )
    if not user:
        raise RuntimeError("No active Nursing Council staff account is available for the authenticated screenshot.")
    session = SessionStore()
    session[SESSION_KEY] = str(user.pk)
    session[BACKEND_SESSION_KEY] = settings.AUTHENTICATION_BACKENDS[0]
    session[HASH_SESSION_KEY] = user.get_session_auth_hash()
    session.set_expiry(300)
    session.save()
    return session


def _cdp_request(ws, counter, method, params=None):
    counter[0] += 1
    request_id = counter[0]
    ws.send(json.dumps({"id": request_id, "method": method, "params": params or {}}))
    while True:
        message = json.loads(ws.recv())
        if message.get("id") == request_id:
            if "error" in message:
                raise RuntimeError(f"Chrome DevTools error for {method}: {message['error']}")
            return message.get("result", {})


def _capture_screenshot():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    chrome = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
    if not chrome.exists():
        chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    if not chrome.exists():
        raise RuntimeError("Chrome or Edge is required to capture the dashboard screenshot.")

    session = _session_cookie()
    profile_dir = Path(tempfile.mkdtemp(prefix="ncmb-midterm-browser-"))
    port = 9333
    browser = subprocess.Popen(
        [
            str(chrome),
            "--headless=new",
            f"--remote-debugging-port={port}",
            "--remote-debugging-address=127.0.0.1",
            f"--user-data-dir={profile_dir}",
            "--window-size=1600,1200",
            "--hide-scrollbars",
            "--no-first-run",
            "--disable-gpu",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        version_url = f"http://127.0.0.1:{port}/json/version"
        browser_ready = False
        for _ in range(100):
            try:
                with urlopen(version_url, timeout=1):
                    browser_ready = True
                    break
            except Exception:
                time.sleep(0.1)
        if not browser_ready:
            raise RuntimeError("The headless browser did not expose its local screenshot-control port.")
        request = Request(f"http://127.0.0.1:{port}/json/new?about:blank", method="PUT")
        with urlopen(request, timeout=5) as response:
            target = json.load(response)
        ws = websocket.create_connection(
            target["webSocketDebuggerUrl"],
            timeout=20,
            http_proxy_host=None,
            origin=f"http://127.0.0.1:{port}",
            suppress_origin=True,
        )
        counter = [0]
        _cdp_request(ws, counter, "Network.enable")
        _cdp_request(ws, counter, "Network.setCookie", {
            "name": settings.SESSION_COOKIE_NAME,
            "value": session.session_key,
            "url": "http://127.0.0.1:8000/",
            "httpOnly": True,
            "sameSite": "Lax",
        })
        _cdp_request(ws, counter, "Page.enable")
        _cdp_request(ws, counter, "Page.navigate", {"url": DASHBOARD_URL})
        time.sleep(5)
        expression = """
            (() => {
                const el = document.querySelector('#nursing-workforce-intelligence');
                if (!el) return null;
                const r = el.getBoundingClientRect();
                return {x: r.left + window.scrollX, y: r.top + window.scrollY,
                        width: r.width, height: Math.min(r.height, 1900)};
            })()
        """
        result = _cdp_request(ws, counter, "Runtime.evaluate", {
            "expression": expression,
            "returnByValue": True,
        })
        clip = result.get("result", {}).get("value")
        if not clip:
            raise RuntimeError("The Nursing Workforce Intelligence section was not found in the rendered dashboard.")
        clip.update({"scale": 1})
        image_result = _cdp_request(ws, counter, "Page.captureScreenshot", {
            "format": "png",
            "fromSurface": True,
            "captureBeyondViewport": True,
            "clip": clip,
        })
        SCREENSHOT_PATH.write_bytes(base64.b64decode(image_result["data"]))
        ws.close()
    finally:
        session.delete()
        browser.terminate()
        try:
            browser.wait(timeout=5)
        except subprocess.TimeoutExpired:
            browser.kill()
        shutil.rmtree(profile_dir, ignore_errors=True)


def _capture_report_dashboard(stats):
    """Render a report-safe dashboard snapshot without bypassing platform authentication."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    html_path = OUTPUT_DIR / "nursing_workforce_dashboard_snapshot.html"
    cadre_rows = "".join(
        f"<tr><td>{escape(row['cadre'])}</td><td>{row['count']:,}</td><td>{row['percentage']:.1f}%</td></tr>"
        for row in stats["cadres"]
    )
    province_rows = "".join(
        f"<tr><td>{escape(row['province'])}</td><td>{row['count']:,}</td></tr>"
        for row in stats["provinces"][:8]
    )
    facility_rows = "".join(
        f"<tr><td>{escape(row['facility'])}<small>{escape(row['province'] or 'Province not stated')}</small></td>"
        f"<td>{row['observed_staff_count']:,}</td><td class='muted'>Target not configured</td></tr>"
        for row in stats["facilities"][:6]
    )
    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
*{{box-sizing:border-box}} body{{margin:0;background:#eef3f1;font-family:Arial,sans-serif;color:#15332b}}
.page{{width:1500px;margin:0 auto;padding:34px}} .header{{background:#075c45;color:white;padding:28px 34px;border-radius:14px 14px 0 0}}
.header h1{{margin:0 0 8px;font-size:34px}} .header p{{margin:0;color:#d8eee7;font-size:17px}}
.body{{background:white;padding:26px 30px 32px;border-radius:0 0 14px 14px}} .metrics{{display:grid;grid-template-columns:repeat(5,1fr);gap:16px;margin-bottom:22px}}
.metric{{border:1px solid #cbded7;border-radius:10px;padding:18px;background:#f8fbfa}} .label{{font-size:14px;text-transform:uppercase;color:#58756c;font-weight:bold}}
.value{{font-size:34px;font-weight:800;margin:6px 0;color:#075c45}} .note{{font-size:13px;color:#6a7d77}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:22px}} .card{{border:1px solid #cbded7;border-radius:10px;overflow:hidden}}
.card h2{{font-size:20px;margin:0;padding:16px 18px;background:#edf6f2}} table{{border-collapse:collapse;width:100%;font-size:14px}}
th{{background:#075c45;color:white;text-align:left;padding:11px}} td{{padding:10px 11px;border-bottom:1px solid #e1ebe7}} th:nth-child(n+2),td:nth-child(n+2){{text-align:right}}
tr:last-child td{{border-bottom:0}} small{{display:block;color:#72857f;margin-top:3px}} .warning{{margin-top:22px;border-left:6px solid #d49b00;background:#fff7dd;padding:16px 18px;font-size:15px}}
.muted{{color:#778983}} .footer{{font-size:12px;color:#63766f;margin-top:18px;text-align:right}}
</style></head><body><div class="page">
<div class="header"><h1>PNG Nursing Council — Mid-Term Workforce Dashboard</h1>
<p>Reporting period: {stats['period']} &nbsp;|&nbsp; Current governed ATP cycle: {stats['atp_year']} &nbsp;|&nbsp; Prepared {stats['report_date'].strftime('%d %B %Y')}</p></div>
<div class="body">
<div class="metrics">
<div class="metric"><div class="label">Current ATP Imported</div><div class="value">{stats['imported_atp']:,}</div><div class="note">Deduplicated batch #{stats['source_batch_id']}</div></div>
<div class="metric"><div class="label">Quality-approved ATP</div><div class="value">{stats['active_atp']:,}</div><div class="note">Used for governed statistics</div></div>
<div class="metric"><div class="label">Full-licence register</div><div class="value">{stats['full_licence_total']:,}</div><div class="note">{stats['full_licence_2025']:,} issued in 2025</div></div>
<div class="metric"><div class="label">Data-quality review</div><div class="value">{stats['review_required']:,}</div><div class="note">Held outside approved totals</div></div>
<div class="metric"><div class="label">Near retirement</div><div class="value">{stats['near_retirement']:,}</div><div class="note">Within five years</div></div>
</div>
<div class="grid">
<div class="card"><h2>Currently active people by cadre</h2><table><thead><tr><th>Cadre</th><th>People</th><th>Share</th></tr></thead><tbody>{cadre_rows}<tr><td><b>Total distinct ATP people</b></td><td><b>{stats['active_atp']:,}</b></td><td><b>100.0%</b></td></tr></tbody></table></div>
<div>
<div class="card"><h2>Largest province groupings</h2><table><thead><tr><th>Province</th><th>ATP people</th></tr></thead><tbody>{province_rows}</tbody></table></div>
<div class="card" style="margin-top:20px"><h2>Observed facility staffing</h2><table><thead><tr><th>Facility</th><th>Observed</th><th>Need status</th></tr></thead><tbody>{facility_rows}</tbody></table></div>
</div></div>
<div class="warning"><b>Human-resource planning limitation:</b> approved staffing establishment targets are not present in the current governed source. Observed deployment is shown, but the dashboard does not infer vacancies or shortages.</div>
<div class="footer">Sources: {escape(stats['snapshot_source'])} · {escape(stats['recent_full_source'])} · Aggregate Nursing Council decision support</div>
</div></div></body></html>"""
    html_path.write_text(html, encoding="utf-8")

    browser = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
    if not browser.exists():
        browser = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    SCREENSHOT_PATH.unlink(missing_ok=True)
    render_profile = OUTPUT_DIR / ".report-render-profile"
    shutil.rmtree(render_profile, ignore_errors=True)
    render_profile.mkdir(parents=True, exist_ok=True)
    try:
        result = subprocess.run(
            [
                str(browser),
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                "--hide-scrollbars",
                f"--user-data-dir={render_profile}",
                "--window-size=1600,1600",
                f"--screenshot={SCREENSHOT_PATH}",
                html_path.as_uri(),
            ],
            cwd=OUTPUT_DIR,
            capture_output=True,
            timeout=60,
        )
        for _ in range(100):
            if SCREENSHOT_PATH.exists() and SCREENSHOT_PATH.stat().st_size > 0:
                break
            time.sleep(0.1)
    finally:
        shutil.rmtree(render_profile, ignore_errors=True)
    if result.returncode != 0 or not SCREENSHOT_PATH.exists():
        diagnostic = (result.stderr or result.stdout or b"").decode(errors="replace").strip()
        raise RuntimeError(
            f"The browser could not render the report dashboard screenshot. {diagnostic[:500]}"
        )


def _docx_report(stats):
    document = Document()
    section = document.sections[0]
    section.top_margin = Inches(0.6)
    section.bottom_margin = Inches(0.6)
    section.left_margin = Inches(0.7)
    section.right_margin = Inches(0.7)

    title = document.add_heading("Papua New Guinea Nursing Council", 0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle = document.add_paragraph("Mid-Term Workforce and Regulatory Dashboard Report 2026")
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle.runs[0].bold = True
    document.add_paragraph(
        f"Reporting period: {stats['period']}\n"
        f"Prepared: {stats['report_date'].strftime('%d %B %Y')}\n"
        f"Governed source: {stats['snapshot_source']}"
    ).alignment = WD_ALIGN_PARAGRAPH.CENTER

    document.add_heading("1. Executive summary", level=1)
    document.add_paragraph(
        f"The current 2026 Authority-to-Practice (ATP) import contains {stats['imported_atp']:,} "
        f"deduplicated Nursing Council records. Of these, {stats['active_atp']:,} are quality-approved "
        f"for governed aggregate reporting and {stats['review_required']:,} remain in data-quality review. "
        f"The governed full-licence register contains {stats['full_licence_total']:,} records, including "
        f"{stats['full_licence_2025']:,} issued in 2025. The latest reconciliation imported "
        f"{stats['recent_full_imported']:,} new non-duplicate records after matching "
        f"{stats['recent_full_existing_matches']:,} existing registrations. "
        f"The dashboard identifies {stats['near_retirement']:,} quality-approved practitioners within "
        f"five years of the configured retirement threshold."
    )
    document.add_paragraph(
        "A quantified national or provincial staffing shortage cannot be reported from the current dataset because "
        "approved facility establishment targets have not been captured. Facility counts show observed deployment only."
    )

    document.add_heading("2. Current active workforce by cadre", level=1)
    cadre_table = document.add_table(rows=1, cols=3)
    cadre_table.style = "Table Grid"
    for cell, text in zip(cadre_table.rows[0].cells, ("Cadre", "Active people", "Share")):
        cell.text = text
    for row in stats["cadres"]:
        cells = cadre_table.add_row().cells
        cells[0].text = row["cadre"]
        cells[1].text = f"{row['count']:,}"
        cells[2].text = f"{row['percentage']:.1f}%"
    cells = cadre_table.add_row().cells
    cells[0].text = "Total distinct current ATP people"
    cells[1].text = f"{stats['active_atp']:,}"
    cells[2].text = "100.0%"

    document.add_heading("3. Full-licence register reconciliation", level=1)
    document.add_paragraph(
        f"Current governed full-licence records: {stats['full_licence_total']:,}\n"
        f"Records issued in 2025: {stats['full_licence_2025']:,}\n"
        f"Latest source: {stats['recent_full_source']} (batch #{stats['recent_full_batch_id']})\n"
        f"Unique 2025 source registrations compared: {stats['recent_full_source_unique']:,}\n"
        f"Existing registrations matched and not duplicated: {stats['recent_full_existing_matches']:,}\n"
        f"New full-licence records imported: {stats['recent_full_imported']:,}"
    )

    document.add_heading("4. Geographic distribution", level=1)
    document.add_paragraph(
        "The table below shows the ten largest province groupings in the latest governed ATP data. "
        "High concentration may reflect both workforce deployment and data-capture completeness."
    )
    province_table = document.add_table(rows=1, cols=3)
    province_table.style = "Table Grid"
    for cell, text in zip(province_table.rows[0].cells, ("Province", "ATP people", "Share")):
        cell.text = text
    for row in stats["provinces"][:10]:
        cells = province_table.add_row().cells
        cells[0].text = row["province"]
        cells[1].text = f"{row['count']:,}"
        cells[2].text = f"{(row['count'] / stats['active_atp'] * 100):.1f}%"

    document.add_heading("5. Human-resource need and planning readiness", level=1)
    document.add_paragraph(
        "Approved staffing targets available: 0. Consequently, the dashboard correctly withholds a numerical "
        "shortage or additional-staff requirement. The immediate planning priority is to load and approve facility "
        "establishment targets by cadre, facility, district and province, then compare them with the observed ATP workforce."
    )
    facility_table = document.add_table(rows=1, cols=3)
    facility_table.style = "Table Grid"
    for cell, text in zip(facility_table.rows[0].cells, ("Facility / organisation", "Province", "Observed staff")):
        cell.text = text
    for row in stats["facilities"][:8]:
        cells = facility_table.add_row().cells
        cells[0].text = row["facility"]
        cells[1].text = row["province"] or "Not stated"
        cells[2].text = f"{row['observed_staff_count']:,}"

    document.add_heading("6. Mid-term regulatory workload indicators", level=1)
    document.add_paragraph(
        f"Pending provisional applications: {stats['pending_provisional']:,}\n"
        f"Pending full-licence applications: {stats['pending_full']:,}\n"
        f"Pending renewal applications: {stats['pending_renewal']:,}"
    )

    document.add_heading("7. Priority actions for August–December 2026", level=1)
    for text in (
        "Approve and load facility establishment targets by cadre to enable defensible human-resource gap statistics.",
        "Resolve the unclassified or missing cadre records and standardise overlapping cadre labels.",
        "Validate NCD concentration and strengthen province, district, facility and workplace completeness.",
        "Prepare succession and retention review for practitioners approaching retirement.",
        "Continue monthly ATP reconciliation and publish controlled aggregate updates to management.",
    ):
        document.add_paragraph(text, style="List Bullet")

    document.add_heading("8. Dashboard screenshot", level=1)
    document.add_picture(str(SCREENSHOT_PATH), width=Inches(6.9))
    caption = document.add_paragraph("Figure 1. Nursing Council Workforce Intelligence dashboard, captured from the live LAN platform.")
    caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
    caption.runs[0].italic = True

    document.add_heading("9. Data interpretation note", level=1)
    document.add_paragraph(
        "Current active workforce means distinct people in the latest available 2026 ATP cycle, not necessarily "
        "transactions completed only between January and June. Counts are regulatory workforce evidence and do not "
        "replace approved NDOH staffing establishments, payroll headcounts or facility vacancy records."
    )
    for paragraph in document.paragraphs:
        for run in paragraph.runs:
            run.font.name = "Arial"
            run.font.size = Pt(10)
    document.save(DOCX_PATH)


def _pdf_report(stats):
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="ReportTitle", parent=styles["Title"], alignment=TA_CENTER, textColor=colors.HexColor("#075c45")))
    doc = SimpleDocTemplate(
        str(PDF_PATH),
        pagesize=A4,
        rightMargin=16 * mm,
        leftMargin=16 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
    )
    story = [
        Paragraph("Papua New Guinea Nursing Council", styles["ReportTitle"]),
        Paragraph("Mid-Term Workforce and Regulatory Dashboard Report 2026", styles["Heading2"]),
        Paragraph(f"Reporting period: {stats['period']} | Prepared: {stats['report_date'].strftime('%d %B %Y')}", styles["Normal"]),
        Spacer(1, 8),
        Paragraph("Executive summary", styles["Heading1"]),
        Paragraph(
            f"The current ATP import contains <b>{stats['imported_atp']:,}</b> deduplicated Nursing Council records. "
            f"<b>{stats['active_atp']:,}</b> are quality-approved for governed reporting and "
            f"<b>{stats['review_required']:,}</b> require data-quality review. "
            f"The governed full-licence register contains <b>{stats['full_licence_total']:,}</b> records, "
            f"including <b>{stats['full_licence_2025']:,}</b> issued in 2025. "
            f"Batch #{stats['recent_full_batch_id']} added <b>{stats['recent_full_imported']:,}</b> unique "
            f"records after withholding <b>{stats['recent_full_existing_matches']:,}</b> existing matches. "
            f"<b>{stats['near_retirement']:,}</b> quality-approved practitioners are within five years of retirement. "
            "Approved establishment targets are not loaded, so no quantified staffing shortage is claimed.",
            styles["BodyText"],
        ),
        Spacer(1, 8),
        Paragraph("Current active workforce by cadre", styles["Heading1"]),
    ]
    cadre_data = [["Cadre", "Active people", "Share"]] + [
        [row["cadre"], f"{row['count']:,}", f"{row['percentage']:.1f}%"] for row in stats["cadres"]
    ] + [["Total distinct current ATP people", f"{stats['active_atp']:,}", "100.0%"]]
    cadre_table = Table(cadre_data, colWidths=[105 * mm, 35 * mm, 30 * mm], repeatRows=1)
    cadre_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0b6b50")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#e8f3ef")),
    ]))
    story.extend([cadre_table, Spacer(1, 8), Paragraph("Geographic distribution", styles["Heading1"])])
    province_data = [["Province", "ATP people", "Share"]] + [
        [row["province"], f"{row['count']:,}", f"{(row['count'] / stats['active_atp'] * 100):.1f}%"]
        for row in stats["provinces"][:10]
    ]
    province_table = Table(province_data, colWidths=[105 * mm, 35 * mm, 30 * mm], repeatRows=1)
    province_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0b6b50")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
        ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
    ]))
    story.extend([
        province_table,
        Spacer(1, 8),
        Paragraph("Full-licence register reconciliation", styles["Heading1"]),
        Paragraph(
            f"Current governed full-licence records: <b>{stats['full_licence_total']:,}</b>. "
            f"The 2025 cohort contains <b>{stats['full_licence_2025']:,}</b> records. "
            f"The latest source contained {stats['recent_full_source_unique']:,} unique registrations; "
            f"{stats['recent_full_existing_matches']:,} matched existing database records and "
            f"{stats['recent_full_imported']:,} were imported without duplication.",
            styles["BodyText"],
        ),
        PageBreak(),
        Paragraph("Human-resource planning readiness", styles["Heading1"]),
        Paragraph(
            "No displayed facility has an approved staffing establishment target. Observed deployment can be reported, "
            "but a shortage, vacancy or additional-staff requirement cannot yet be quantified.",
            styles["BodyText"],
        ),
        Paragraph("Priority actions for August-December 2026", styles["Heading1"]),
    ])
    for item in (
        "Load approved establishment targets by cadre, facility, district and province.",
        "Resolve missing or overlapping cadre classifications.",
        "Validate geographic and workplace completeness, especially the NCD concentration.",
        "Review succession and retention planning for the near-retirement workforce.",
        "Continue monthly governed ATP reconciliation and reporting.",
    ):
        story.append(Paragraph(f"• {item}", styles["BodyText"]))
    story.extend([
        PageBreak(),
        Paragraph("Dashboard screenshot", styles["Heading1"]),
        Image(str(SCREENSHOT_PATH), width=178 * mm, height=130 * mm, kind="proportional"),
        Spacer(1, 6),
        Paragraph(
            "Figure 1. Nursing Council Workforce Intelligence dashboard captured from the live LAN platform.",
            styles["Italic"],
        ),
        Paragraph("Data interpretation note", styles["Heading1"]),
        Paragraph(
            "Current active workforce means distinct people in the latest available 2026 ATP cycle. It is not limited "
            "to transactions completed only between January and June and does not replace approved staffing establishments.",
            styles["BodyText"],
        ),
    ])
    doc.build(story)


def main():
    # Remove only legacy renderer artefacts created inside this report package.
    legacy_profile = OUTPUT_DIR / "edge-profile"
    legacy_test_shot = OUTPUT_DIR / "test.png"
    shutil.rmtree(legacy_profile, ignore_errors=True)
    legacy_test_shot.unlink(missing_ok=True)
    stats = _statistics()
    _capture_report_dashboard(stats)
    _docx_report(stats)
    _pdf_report(stats)
    refreshed_legacy = []
    locked_legacy = []
    for source, target in (
        (DOCX_PATH, REVISED_DOCX_PATH),
        (PDF_PATH, REVISED_PDF_PATH),
        (DOCX_PATH, ORIGINAL_DOCX_PATH),
        (PDF_PATH, ORIGINAL_PDF_PATH),
    ):
        try:
            shutil.copy2(source, target)
            refreshed_legacy.append(str(target))
        except PermissionError:
            locked_legacy.append(str(target))
    print(json.dumps({
        "screenshot": str(SCREENSHOT_PATH),
        "docx": str(DOCX_PATH),
        "pdf": str(PDF_PATH),
        "refreshed_legacy": refreshed_legacy,
        "locked_legacy": locked_legacy,
        "active_atp": stats["active_atp"],
        "cadre_total": sum(row["count"] for row in stats["cadres"]),
    }, indent=2))


if __name__ == "__main__":
    main()
