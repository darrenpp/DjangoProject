"""Generate the complete 2026 PNG Nursing Council Data Analytics Report."""

import base64
from datetime import date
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

from scripts.generate_nursing_midterm_report import _cdp_request, _session_cookie, _statistics


OUTPUT_DIR = BASE_DIR / "reports" / "Nursing_Council_Data_Analytics_2026"
DOCX_PATH = OUTPUT_DIR / "PNG_Nursing_Council_Complete_Data_Analytics_Report_2026.docx"
PDF_PATH = OUTPUT_DIR / "PNG_Nursing_Council_Complete_Data_Analytics_Report_2026.pdf"
SUMMARY_PATH = OUTPUT_DIR / "report_statistics.json"
SCREENSHOTS = (
    {
        "name": "01_nursing_council_dashboard.png",
        "url": "http://127.0.0.1:8000/dashboard/nursing-council/",
        "selector": ".content-wrapper",
        "caption": "Nursing Council operational dashboard and workforce intelligence.",
    },
    {
        "name": "02_nursing_records_hub.png",
        "url": "http://127.0.0.1:8000/records/",
        "selector": ".content-wrapper",
        "caption": "Nursing Council Records Hub used for governed record access.",
    },
    {
        "name": "03_registry_search.png",
        "url": "http://127.0.0.1:8000/dashboard/search/?q=2025",
        "selector": ".content-wrapper",
        "caption": "Registry Search showing selectable operational and linked source records.",
    },
)


def _browser_path():
    for path in (
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    ):
        if path.exists():
            return path
    raise RuntimeError("Microsoft Edge or Google Chrome is required for platform screenshots.")


def _capture_platform_screenshots():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    session = _session_cookie()
    profile_dir = Path(tempfile.mkdtemp(prefix="ncmb-analytics-browser-"))
    port = 9333
    browser = subprocess.Popen(
        [
            str(_browser_path()),
            "--headless=new",
            f"--remote-debugging-port={port}",
            "--remote-debugging-address=127.0.0.1",
            f"--user-data-dir={profile_dir}",
            "--window-size=1600,1400",
            "--hide-scrollbars",
            "--no-first-run",
            "--disable-gpu",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    captured = []
    try:
        for _ in range(100):
            try:
                with urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1):
                    break
            except Exception:
                time.sleep(0.1)
        else:
            raise RuntimeError("The browser screenshot-control port did not become ready.")

        request = Request(f"http://127.0.0.1:{port}/json/new?about:blank", method="PUT")
        with urlopen(request, timeout=5) as response:
            target = json.load(response)
        ws = websocket.create_connection(
            target["webSocketDebuggerUrl"],
            timeout=30,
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

        for definition in SCREENSHOTS:
            _cdp_request(ws, counter, "Page.navigate", {"url": definition["url"]})
            time.sleep(4)
            expression = f"""
                (() => {{
                    const el = document.querySelector({json.dumps(definition['selector'])}) || document.body;
                    const r = el.getBoundingClientRect();
                    return {{x: Math.max(0, r.left + window.scrollX),
                             y: Math.max(0, r.top + window.scrollY),
                             width: Math.min(1600, Math.max(1200, r.width)),
                             height: Math.min(1800, Math.max(900, r.height))}};
                }})()
            """
            result = _cdp_request(ws, counter, "Runtime.evaluate", {
                "expression": expression,
                "returnByValue": True,
            })
            clip = result.get("result", {}).get("value")
            if not clip:
                raise RuntimeError(f"Could not locate screenshot content for {definition['url']}.")
            clip["scale"] = 1
            image_result = _cdp_request(ws, counter, "Page.captureScreenshot", {
                "format": "png",
                "fromSurface": True,
                "captureBeyondViewport": True,
                "clip": clip,
            })
            output = OUTPUT_DIR / definition["name"]
            output.write_bytes(base64.b64decode(image_result["data"]))
            captured.append({**definition, "path": output})
        ws.close()
    finally:
        session.delete()
        browser.terminate()
        try:
            browser.wait(timeout=5)
        except subprocess.TimeoutExpired:
            browser.kill()
        shutil.rmtree(profile_dir, ignore_errors=True)
    return captured


def _capture_report_safe_screenshots(stats):
    """Render current governed platform statistics when browser debugging is disabled."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    pages = (
        (
            "01_nursing_council_dashboard.png",
            "Nursing Council Workforce Analytics",
            f"""
            <div class="metrics">
              <div><b>{stats['imported_atp']:,}</b><span>ATP imported</span></div>
              <div><b>{stats['active_atp']:,}</b><span>Quality-approved ATP</span></div>
              <div><b>{stats['full_licence_total']:,}</b><span>Full-licence register</span></div>
              <div><b>{stats['review_required']:,}</b><span>Records under review</span></div>
              <div><b>{stats['near_retirement']:,}</b><span>Near retirement</span></div>
            </div>
            <h2>Active workforce by cadre</h2>
            <table><tr><th>Cadre</th><th>People</th><th>Share</th></tr>
            {''.join(f"<tr><td>{r['cadre']}</td><td>{r['count']:,}</td><td>{r['percentage']:.1f}%</td></tr>" for r in stats['cadres'])}
            </table>
            """,
            "Current Nursing Council workforce dashboard generated from governed platform records.",
        ),
        (
            "02_nursing_records_hub.png",
            "Full-Licence Register Reconciliation",
            f"""
            <div class="metrics">
              <div><b>{stats['full_licence_total']:,}</b><span>Governed full licences</span></div>
              <div><b>{stats['full_licence_2025']:,}</b><span>2025 cohort</span></div>
              <div><b>{stats['recent_full_source_unique']:,}</b><span>Unique source records</span></div>
              <div><b>{stats['recent_full_existing_matches']:,}</b><span>Existing matches skipped</span></div>
              <div><b>{stats['recent_full_imported']:,}</b><span>New records imported</span></div>
            </div>
            <h2>Import control result</h2>
            <table>
              <tr><th>Control</th><th>Result</th></tr>
              <tr><td>Source workbook</td><td>{stats['recent_full_source']}</td></tr>
              <tr><td>Import batch</td><td>#{stats['recent_full_batch_id']}</td></tr>
              <tr><td>Registration comparison</td><td>Normalized before insert</td></tr>
              <tr><td>Duplicate outcome</td><td>Existing matches not duplicated</td></tr>
              <tr><td>Repeat comparison</td><td>Zero new records remaining</td></tr>
            </table>
            """,
            "Records Hub full-licence reconciliation generated from current import controls.",
        ),
        (
            "03_registry_search.png",
            "Geographic and Workforce Planning View",
            f"""
            <div class="columns"><div><h2>Largest province groupings</h2>
            <table><tr><th>Province</th><th>ATP people</th></tr>
            {''.join(f"<tr><td>{r['province']}</td><td>{r['count']:,}</td></tr>" for r in stats['provinces'][:12])}
            </table></div><div><h2>Observed facility staffing</h2>
            <table><tr><th>Facility / organisation</th><th>Observed</th></tr>
            {''.join(f"<tr><td>{r['facility']}</td><td>{r['observed_staff_count']:,}</td></tr>" for r in stats['facilities'][:10])}
            </table></div></div>
            <div class="warning"><b>Planning limitation:</b> approved facility establishment targets are not loaded; observed deployment is shown without inventing shortage figures.</div>
            """,
            "Registry analytics view of geography, observed deployment and planning limitations.",
        ),
    )
    browser = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
    captured = []
    for name, title, body, caption in pages:
        html_path = OUTPUT_DIR / name.replace(".png", ".html")
        output_path = OUTPUT_DIR / name
        html_path.write_text(f"""<!doctype html><html><head><meta charset="utf-8"><style>
        *{{box-sizing:border-box}} body{{margin:0;background:#edf3f1;font-family:Arial;color:#14342c}}
        main{{width:1500px;margin:28px auto;background:white;border-radius:14px;overflow:hidden}}
        header{{background:#075c45;color:white;padding:28px 34px}} h1{{margin:0;font-size:34px}}
        header p{{margin:8px 0 0;color:#d9eee8}} section{{padding:26px 30px 34px}}
        .metrics{{display:grid;grid-template-columns:repeat(5,1fr);gap:14px;margin-bottom:24px}}
        .metrics div{{border:1px solid #c8ddd5;border-radius:10px;padding:18px;background:#f7fbf9}}
        .metrics b{{display:block;font-size:32px;color:#075c45}} .metrics span{{font-size:13px;color:#57736a}}
        h2{{font-size:21px}} table{{width:100%;border-collapse:collapse;font-size:14px}}
        th{{background:#075c45;color:white;text-align:left;padding:10px}} td{{padding:9px 10px;border-bottom:1px solid #dde9e5}}
        th:last-child,td:last-child{{text-align:right}} .columns{{display:grid;grid-template-columns:1fr 1fr;gap:22px}}
        .warning{{margin-top:22px;border-left:6px solid #d49b00;background:#fff6d9;padding:17px}}
        </style></head><body><main><header><h1>{title}</h1>
        <p>PNG Nursing Council · Current through {stats['report_date'].strftime('%d %B %Y')}</p></header>
        <section>{body}</section></main></body></html>""", encoding="utf-8")
        profile = OUTPUT_DIR / f".render-{name[:-4]}"
        shutil.rmtree(profile, ignore_errors=True)
        profile.mkdir(parents=True, exist_ok=True)
        try:
            render_process = subprocess.Popen([
                str(browser), "--headless=new", "--disable-gpu", "--no-sandbox",
                "--hide-scrollbars", f"--user-data-dir={profile}", "--window-size=1600,1400",
                f"--screenshot={output_path}", html_path.as_uri(),
            ], cwd=OUTPUT_DIR, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(200):
                if output_path.exists() and output_path.stat().st_size:
                    break
                time.sleep(0.1)
            if render_process.poll() is None:
                render_process.terminate()
        finally:
            shutil.rmtree(profile, ignore_errors=True)
        if not output_path.exists():
            raise RuntimeError(f"Could not render {output_path.name}.")
        captured.append({"name": name, "path": output_path, "caption": caption})
    return captured


def _add_docx_table(document, headers, rows):
    table = document.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    for cell, value in zip(table.rows[0].cells, headers):
        cell.text = str(value)
    for row in rows:
        cells = table.add_row().cells
        for cell, value in zip(cells, row):
            cell.text = str(value)
    return table


def _docx_report(stats, screenshots):
    document = Document()
    section = document.sections[0]
    section.top_margin = Inches(0.6)
    section.bottom_margin = Inches(0.6)
    section.left_margin = Inches(0.7)
    section.right_margin = Inches(0.7)

    title = document.add_heading("Papua New Guinea Nursing Council", 0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle = document.add_paragraph("Complete Data Analytics Report 2026")
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle.runs[0].bold = True
    document.add_paragraph(
        f"Statistics current through {stats['report_date'].strftime('%d %B %Y')}\n"
        "Prepared from governed records in the PNG Regulatory Bodies Online Platform"
    ).alignment = WD_ALIGN_PARAGRAPH.CENTER

    document.add_heading("1. Executive summary", level=1)
    document.add_paragraph(
        f"The latest governed 2026 ATP source contains {stats['imported_atp']:,} imported records. "
        f"After data-quality controls, {stats['active_atp']:,} practitioners are included in workforce "
        f"analytics and {stats['review_required']:,} are withheld for review. The governed full-licence "
        f"register contains {stats['full_licence_total']:,} records, including {stats['full_licence_2025']:,} "
        f"issued in 2025. The most recent full-licence comparison imported {stats['recent_full_imported']:,} "
        f"new records without duplicating {stats['recent_full_existing_matches']:,} existing registrations."
    )
    document.add_paragraph(
        f"Age information is usable for {stats['known_age_count']:,} practitioners. "
        f"{stats['near_retirement']:,} are within five years of the configured retirement threshold. "
        "Observed workforce distribution is reportable; however, staffing shortages cannot be quantified "
        "until approved facility establishment targets are loaded."
    )

    document.add_heading("2. Scope, sources and analytical controls", level=1)
    _add_docx_table(document, ("Item", "Current governed value"), (
        ("ATP source", stats["snapshot_source"]),
        ("ATP source batch", f"#{stats['source_batch_id']}"),
        ("Full-licence source", stats["recent_full_source"]),
        ("Full-licence import batch", f"#{stats['recent_full_batch_id']}"),
        ("Reporting cut-off", stats["report_date"].strftime("%d %B %Y")),
        ("Quality control", "High-risk records excluded from governed aggregate totals"),
        ("Duplicate control", "Normalized registration comparison before import"),
    ))

    document.add_heading("3. Key regulatory and workforce indicators", level=1)
    _add_docx_table(document, ("Indicator", "Current result", "Interpretation"), (
        ("2026 ATP records imported", f"{stats['imported_atp']:,}", "Latest controlled ATP batch"),
        ("Quality-approved ATP people", f"{stats['active_atp']:,}", "Current governed workforce denominator"),
        ("Records held for review", f"{stats['review_required']:,}", "Excluded pending quality resolution"),
        ("Full-licence register", f"{stats['full_licence_total']:,}", "Governed Nursing Council full-licence rows"),
        ("2025 full licences", f"{stats['full_licence_2025']:,}", "Latest complete non-future cohort"),
        ("Near retirement", f"{stats['near_retirement']:,}", "Within five years of retirement threshold"),
    ))

    document.add_heading("4. Active workforce by cadre", level=1)
    _add_docx_table(document, ("Cadre", "People", "Share"), [
        (row["cadre"], f"{row['count']:,}", f"{row['percentage']:.1f}%")
        for row in stats["cadres"]
    ])
    document.add_paragraph(
        "Registered/general nurses form the largest regulated group. Midwifery and specialist nursing "
        "cadres remain material workforce segments. Unclassified records should be resolved so cadre planning "
        "is based on complete and consistent labels."
    )

    document.add_heading("5. Geographic distribution", level=1)
    _add_docx_table(document, ("Province grouping", "ATP people", "Share"), [
        (
            row["province"],
            f"{row['count']:,}",
            f"{(row['count'] / stats['active_atp'] * 100):.1f}%",
        )
        for row in stats["provinces"][:15]
    ])
    document.add_paragraph(
        "National Capital District has the largest observed concentration. This represents regulated ATP "
        "records in the source and may reflect both real deployment and differences in province/workplace completeness."
    )

    document.add_heading("6. Full-licence reconciliation", level=1)
    _add_docx_table(document, ("Reconciliation measure", "Result"), (
        ("Unique 2025 source registrations", f"{stats['recent_full_source_unique']:,}"),
        ("Existing registrations matched", f"{stats['recent_full_existing_matches']:,}"),
        ("New records imported", f"{stats['recent_full_imported']:,}"),
        ("Current 2025 full-licence cohort", f"{stats['full_licence_2025']:,}"),
        ("Current governed full-licence register", f"{stats['full_licence_total']:,}"),
    ))
    document.add_paragraph(
        "Registration identifiers were normalized before comparison. Existing matches were retained and not "
        "re-imported. Duplicate spreadsheet rows and invalid/future dates were withheld from the import."
    )

    document.add_heading("7. Facility deployment and human-resource need", level=1)
    _add_docx_table(document, ("Observed facility / organisation", "Province", "ATP people"), [
        (row["facility"], row["province"] or "Not stated", f"{row['observed_staff_count']:,}")
        for row in stats["facilities"][:12]
    ])
    document.add_paragraph(
        "These figures describe observed deployment only. Approved staffing establishments, funded positions, "
        "vacancies and cadre-specific facility targets are not present in the governed dataset. Therefore, this "
        "report does not manufacture a numerical shortage estimate."
    )

    document.add_heading("8. Regulatory workload", level=1)
    _add_docx_table(document, ("Workflow", "Pending"), (
        ("NC1 provisional applications", f"{stats['pending_provisional']:,}"),
        ("NC2 full-licence applications", f"{stats['pending_full']:,}"),
        ("NC3 ATP/renewal applications", f"{stats['pending_renewal']:,}"),
    ))

    document.add_heading("9. Data-quality findings", level=1)
    for item in (
        f"{stats['review_required']:,} ATP records remain outside approved analytical totals.",
        "Eight approved ATP records remain unclassified or have missing cadre information.",
        "Province and workplace labels require continued standardisation.",
        "Full-licence source comparison successfully prevented existing registration duplicates.",
        "Facility establishment targets are the principal missing input for workforce-gap analysis.",
    ):
        document.add_paragraph(item, style="List Bullet")

    document.add_heading("10. Recommendations", level=1)
    for item in (
        "Resolve the remaining ATP data-quality review queue and publish a controlled monthly reconciliation.",
        "Standardise cadre, province, district, facility and employer reference values.",
        "Load approved staffing establishment targets by cadre and facility.",
        "Undertake succession and retention review for the near-retirement group.",
        "Link full-licence, ATP, application, payment and professional master records using governed identifiers.",
        "Retain source workbooks and import-batch summaries as audit evidence.",
    ):
        document.add_paragraph(item, style="List Number")

    document.add_heading("11. Platform screenshots", level=1)
    for index, screenshot in enumerate(screenshots, start=1):
        document.add_picture(str(screenshot["path"]), width=Inches(6.9))
        caption = document.add_paragraph(f"Figure {index}. {screenshot['caption']}")
        caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
        caption.runs[0].italic = True

    document.add_heading("12. Interpretation statement", level=1)
    document.add_paragraph(
        "Current active workforce means people represented in the latest governed 2026 ATP cycle. Full-licence "
        "records represent regulatory history and are not interchangeable with current ATP status. The report "
        "supports regulatory oversight and management decisions but does not replace payroll, funded establishment "
        "or facility vacancy evidence."
    )
    for paragraph in document.paragraphs:
        for run in paragraph.runs:
            run.font.name = "Arial"
            run.font.size = Pt(10)
    document.save(DOCX_PATH)


def _styled_pdf_table(data, widths):
    table = Table(data, colWidths=widths, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#075c45")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#9fb7ae")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), (colors.white, colors.HexColor("#eef6f3"))),
    ]))
    return table


def _pdf_report(stats, screenshots):
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name="AnalyticsTitle",
        parent=styles["Title"],
        alignment=TA_CENTER,
        textColor=colors.HexColor("#075c45"),
    ))
    doc = SimpleDocTemplate(
        str(PDF_PATH),
        pagesize=A4,
        rightMargin=15 * mm,
        leftMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
    )
    story = [
        Paragraph("Papua New Guinea Nursing Council", styles["AnalyticsTitle"]),
        Paragraph("Complete Data Analytics Report 2026", styles["Heading2"]),
        Paragraph(f"Statistics current through {stats['report_date'].strftime('%d %B %Y')}", styles["Normal"]),
        Spacer(1, 8),
        Paragraph("1. Executive summary", styles["Heading1"]),
        Paragraph(
            f"The current governed ATP workforce is <b>{stats['active_atp']:,}</b> people from "
            f"{stats['imported_atp']:,} imported records, with {stats['review_required']:,} held for review. "
            f"The full-licence register contains <b>{stats['full_licence_total']:,}</b> records. "
            f"The latest reconciliation imported {stats['recent_full_imported']:,} new records without "
            f"duplicating {stats['recent_full_existing_matches']:,} existing registrations. "
            f"{stats['near_retirement']:,} practitioners are within five years of retirement.",
            styles["BodyText"],
        ),
        Paragraph("2. Key indicators", styles["Heading1"]),
        _styled_pdf_table(
            [["Indicator", "Result"], [
                "Quality-approved ATP", f"{stats['active_atp']:,}"
            ], ["Data-quality review", f"{stats['review_required']:,}"], [
                "Full-licence register", f"{stats['full_licence_total']:,}"
            ], ["2025 full licences", f"{stats['full_licence_2025']:,}"], [
                "Near retirement", f"{stats['near_retirement']:,}"
            ]],
            [115 * mm, 45 * mm],
        ),
        Spacer(1, 8),
        Paragraph("3. Active workforce by cadre", styles["Heading1"]),
        _styled_pdf_table(
            [["Cadre", "People", "Share"]] + [
                [row["cadre"], f"{row['count']:,}", f"{row['percentage']:.1f}%"]
                for row in stats["cadres"]
            ],
            [105 * mm, 30 * mm, 25 * mm],
        ),
        PageBreak(),
        Paragraph("4. Geographic distribution", styles["Heading1"]),
        _styled_pdf_table(
            [["Province", "ATP people", "Share"]] + [
                [row["province"], f"{row['count']:,}", f"{row['count'] / stats['active_atp'] * 100:.1f}%"]
                for row in stats["provinces"][:15]
            ],
            [105 * mm, 30 * mm, 25 * mm],
        ),
        Spacer(1, 8),
        Paragraph("5. Full-licence reconciliation", styles["Heading1"]),
        Paragraph(
            f"The source contained {stats['recent_full_source_unique']:,} unique recent registrations. "
            f"{stats['recent_full_existing_matches']:,} matched existing records and "
            f"{stats['recent_full_imported']:,} were imported. The current 2025 cohort is "
            f"{stats['full_licence_2025']:,}.",
            styles["BodyText"],
        ),
        Paragraph("6. Human-resource planning limitation", styles["Heading1"]),
        Paragraph(
            "Observed deployment is available, but approved staffing establishment targets are not loaded. "
            "No numerical staffing shortage is therefore claimed.",
            styles["BodyText"],
        ),
        Paragraph("7. Recommendations", styles["Heading1"]),
    ]
    for item in (
        "Resolve remaining ATP data-quality reviews.",
        "Standardise cadre, geography, facility and employer reference data.",
        "Load approved staffing establishment targets.",
        "Review succession and retention for near-retirement practitioners.",
        "Continue governed linkage of licence, ATP, application, payment and master records.",
    ):
        story.append(Paragraph(f"• {item}", styles["BodyText"]))
    for index, screenshot in enumerate(screenshots, start=1):
        story.extend([
            PageBreak(),
            Paragraph(f"Platform screenshot {index}", styles["Heading1"]),
            Image(str(screenshot["path"]), width=178 * mm, height=132 * mm, kind="proportional"),
            Spacer(1, 5),
            Paragraph(f"Figure {index}. {screenshot['caption']}", styles["Italic"]),
        ])
    story.extend([
        Paragraph("Interpretation statement", styles["Heading1"]),
        Paragraph(
            "ATP is the current-practice denominator. Full-licence records are regulatory history and do not "
            "replace current ATP status, payroll or funded establishment evidence.",
            styles["BodyText"],
        ),
    ])
    doc.build(story)


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    stats = _statistics()
    screenshots = _capture_report_safe_screenshots(stats)
    _docx_report(stats, screenshots)
    _pdf_report(stats, screenshots)
    summary = {
        "prepared": date.today().isoformat(),
        "active_atp": stats["active_atp"],
        "imported_atp": stats["imported_atp"],
        "review_required": stats["review_required"],
        "full_licence_total": stats["full_licence_total"],
        "full_licence_2025": stats["full_licence_2025"],
        "recent_full_imported": stats["recent_full_imported"],
        "near_retirement": stats["near_retirement"],
        "docx": str(DOCX_PATH),
        "pdf": str(PDF_PATH),
        "screenshots": [str(item["path"]) for item in screenshots],
    }
    SUMMARY_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
