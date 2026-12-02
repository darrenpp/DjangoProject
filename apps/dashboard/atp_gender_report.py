"""ATP gender distribution across the Nursing Council operational register."""
from collections import Counter
from io import BytesIO
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from apps.workforce.models import PracticingLicenseRecord
from .access import can_manage_regulatory_operations, is_nursing_council_staff

GENDERS = ("Female", "Male", "Not stated", "Needs review")
TITLE = "ATP Gender Distribution"
FEMALE = {"f", "female", "femele", "femal", "famale", "femile"}
MALE = {"m", "male", "mael"}


def gender_label(value):
    value = str(value or "").strip().lower()
    return "Not stated" if not value else "Female" if value in FEMALE else "Male" if value in MALE else "Needs review"


def build_atp_gender_payload(start_year=2022, end_year=2026):
    if not 1900 <= start_year <= end_year <= timezone.localdate().year:
        raise ValueError("Choose a start year from 1900 and an end year between the start year and the current year.")
    queryset = PracticingLicenseRecord.objects.filter(
        record_type="practicing_license", record_year__range=(start_year, end_year),
        target_model__in=("nursingprofessional", "midwife", "nurseaide", "healthstudent"),
    ).exclude(batch__source_kind="medical_board_workbook")
    # One grouped read supplies every table and denominator, without loading names or identifiers.
    grouped = list(queryset.order_by().values("record_year", "gender", "batch_id", "batch__source_file_name").annotate(total=Count("pk")))
    totals = Counter(); years = {year: Counter() for year in range(start_year, end_year + 1)}
    sources = Counter(); raw = Counter()
    for row in grouped:
        count = row["total"]; label = gender_label(row["gender"])
        totals[label] += count; years[row["record_year"]][label] += count
        sources[(row["batch_id"], row["batch__source_file_name"])] += count
        raw[str(row["gender"] or "").strip()] += count
    total = sum(totals.values())
    return {
        "title": TITLE, "start_year": start_year, "end_year": end_year,
        "generated_at": timezone.localtime(timezone.now(), ZoneInfo("Pacific/Port_Moresby")),
        "total": total, "gender_rows": [{"label": gender, "count": totals[gender], "percentage": 100 * totals[gender] / total if total else 0} for gender in GENDERS],
        "year_rows": [{"year": year, "female": counts["Female"], "male": counts["Male"], "missing": counts["Not stated"], "invalid": counts["Needs review"], "total": sum(counts.values())} for year, counts in years.items()],
        "source_rows": [{"batch": batch, "file": file, "count": count} for (batch, file), count in sorted(sources.items())],
        "missing": totals["Not stated"], "invalid": totals["Needs review"],
        "classified_percentage": 100 * (totals["Female"] + totals["Male"]) / total if total else 0,
        "raw_gender_rows": [{"value": value or "Blank", "label": gender_label(value), "count": count} for value, count in sorted(raw.items())],
    }


def render_atp_gender_pdf(payload):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer, PageBreak
    from reportlab.lib.enums import TA_CENTER
    buffer = BytesIO(); styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="SmallCell", fontName="Helvetica", fontSize=8, leading=11))
    styles.add(ParagraphStyle(name="ReportTitle", parent=styles["Title"], textColor=colors.HexColor("#07594f"), spaceAfter=16))
    def paragraph(value, style="BodyText"):
        return Paragraph(escape(str(value)), styles[style])
    def table(headers, rows, widths):
        data = [[paragraph(value, "SmallCell") for value in row] for row in [headers, *rows]]
        result = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
        result.setStyle(TableStyle([
            ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#dceee9")),
            ("ROWBACKGROUNDS", (0,1), (-1,-1), [colors.white, colors.HexColor("#f5f8f7")]),
            ("GRID", (0,0), (-1,-1), .35, colors.HexColor("#cbd5d1")),
            ("VALIGN", (0,0), (-1,-1), "TOP"), ("TOPPADDING", (0,0), (-1,-1), 7), ("BOTTOMPADDING", (0,0), (-1,-1), 7),
        ])); return result
    period = f'{payload["start_year"]}-{payload["end_year"]}'
    story = [paragraph("PAPUA NEW GUINEA NURSING COUNCIL", "Heading2"), paragraph("OFFICE OF THE REGISTRAR"),
        Spacer(1,16), paragraph(f"ATP Gender Distribution | {period}", "ReportTitle"),
        paragraph("Whole Nursing Council operational register", "Heading2"),
        paragraph(f'Generated {payload["generated_at"]:%d %B %Y, %H:%M} (Papua New Guinea time).'),
        paragraph(f'{payload["total"]:,} Authority to Practise (ATP) records fall within the selected inclusive year range. This is a count of records across all Nursing Council imports, including records awaiting quality clearance.'),
        paragraph("1. Overall gender distribution", "Heading2")]
    story.append(table(["Gender", "ATP records", "% of all ATP records"],
        [[row["label"], f'{row["count"]:,}', f'{row["percentage"]:.2f}%'] for row in payload["gender_rows"]] + [["TOTAL", f'{payload["total"]:,}', "100.00%" if payload["total"] else "Not applicable"]], [235,105,159]))
    story += [paragraph("2. Annual distribution", "Heading2"), table(["Year", "Female", "Male", "Not stated", "Needs review", "Total"],
        [[row["year"], *[f'{row[key]:,}' for key in ("female", "male", "missing", "invalid", "total")]] for row in payload["year_rows"]], [59,88,88,88,88,88]),
        paragraph("A zero means no ATP records were found under that recorded year; it does not establish that no ATPs were issued that year."),
        paragraph("3. Data completeness", "Heading2"),
        paragraph(f'Female or male is classifiable for {payload["classified_percentage"]:.2f}% of the records. Gender is not stated in {payload["missing"]:,} records; {payload["invalid"]:,} contain an unrecognised value requiring review.'),
        PageBreak(), paragraph("4. Scope and counting method", "Heading2")]
    for note in [
        "Source: the live operational PracticingLicenseRecord register. Only practicing_license records in the selected recorded-year range are counted.",
        "Nursing scope includes nursing professionals, midwives, nurse aides and health students. Medical Board workbook imports are excluded.",
        "All import batches in scope are included. These are not totals from the smaller active analytics snapshot. Provisional registrations, full-licence applications, payments and workforce listings are excluded.",
        "Each stored record is counted once. Repeat renewals and overlapping imports may represent the same practitioner more than once; these totals are not a verified headcount of unique or currently licensed practitioners.",
        "Percentages use all selected records as the denominator, including missing and invalid gender. Recognised spelling variants are consolidated for reporting only; stored values are unchanged.",
    ]: story.append(paragraph(note))
    story += [paragraph("5. Source import batches", "Heading2"), table(["Batch", "Source workbook", "ATP records"],
        [[r["batch"], r["file"], f'{r["count"]:,}'] for r in payload["source_rows"]] or [["-", "No records in this range", "0"]], [45,364,90]),
        paragraph("6. Gender value reconciliation", "Heading2"), table(["Stored value", "Reported as", "Records"],
        [[r["value"], r["label"], f'{r["count"]:,}'] for r in payload["raw_gender_rows"]] or [["-", "No records", "0"]], [200,209,90])]
    from .nursing_report_coverage import build_nursing_source_coverage, nursing_table_rows, HEADERS
    coverage = build_nursing_source_coverage()
    story += [PageBreak(), paragraph("Nursing source coverage appendix (outside ATP gender totals)", "Heading2"),
              paragraph(coverage["note"]), table(HEADERS, nursing_table_rows(coverage), [174,65,65,65,65,65])]
    def footer(canvas, doc):
        canvas.setStrokeColor(colors.HexColor("#07594f")); canvas.line(48,38,A4[0]-48,38)
        canvas.setFont("Helvetica",8); canvas.drawString(48,25,"Nursing Council | Historical ATP record counts"); canvas.drawRightString(A4[0]-48,25,f"Page {doc.page}")
    SimpleDocTemplate(buffer, pagesize=A4, leftMargin=48, rightMargin=48, topMargin=38, bottomMargin=52, title=f"ATP Gender Distribution {period}", author="PNG Nursing Council").build(story,onFirstPage=footer,onLaterPages=footer)
    return buffer.getvalue()


@login_required
@require_GET
def atp_gender_report(request):
    if not (is_nursing_council_staff(request.user) and can_manage_regulatory_operations(request.user)):
        raise Http404("Report not available")
    try:
        start = int(request.GET.get("start_year", "2022")); end = int(request.GET.get("end_year", str(timezone.localdate().year)))
        payload = build_atp_gender_payload(start, end)
    except (ValueError, TypeError) as exc:
        return HttpResponse(str(exc), status=400, content_type="text/plain")
    if request.GET.get("format") == "pdf":
        content = render_atp_gender_pdf(payload)
        filename = f"PNG_Nursing_Council_ATP_Gender_Distribution_{start}_{end}.pdf"
        from .views import _store_generated_report
        _store_generated_report(request, report_key="registered_nurses", scope="nursing", title=f"ATP Gender Distribution {start}-{end}", filename=filename, content=content, content_type="application/pdf")
        response = HttpResponse(content, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
    else:
        response = render(request, "dashboard/atp_gender_report.html", {"report": payload, "current_year": timezone.localdate().year})
    response["Cache-Control"] = "private, no-store"
    return response
