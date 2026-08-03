"""Create a clean recent-year full-licence workbook from side-by-side Nursing data."""

from copy import copy
from datetime import date, datetime
from pathlib import Path

import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


SOURCE = Path(r"C:\Users\darre\Downloads\Nursing data 2026.xlsx")
OUTPUT_DIR = Path(__file__).resolve().parents[1] / "reports" / "Nursing_Full_Licence_Recent"
OUTPUT = OUTPUT_DIR / "Nursing_data_2026_full_licence_recent_2025.xlsx"
SOURCE_SHEET = "SCHOOLS DATA 2010 TILL CURRE(2)"
HEADER_ROW = 4
DATA_START_ROW = 5
FULL_LICENCE_DATE_COLUMN = 14  # N
LATEST_RELIABLE_YEAR = 2025
SOURCE_COLUMNS = 18  # A:R


def parse_date(value):
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    parsed = pd.to_datetime(str(value).strip(), errors="coerce", dayfirst=True)
    return None if pd.isna(parsed) else parsed.to_pydatetime()


def copy_cell(source, target):
    target.value = source.value
    if source.has_style:
        target.font = copy(source.font)
        target.fill = copy(source.fill)
        target.border = copy(source.border)
        target.alignment = copy(source.alignment)
        target.number_format = source.number_format
        target.protection = copy(source.protection)


def add_common_headers(source_sheet, target_sheet, title):
    target_sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=20)
    target_sheet.cell(1, 1, title)
    target_sheet.cell(1, 1).font = Font(size=16, bold=True, color="FFFFFF")
    target_sheet.cell(1, 1).fill = PatternFill("solid", fgColor="0B6B50")
    target_sheet.cell(1, 1).alignment = Alignment(horizontal="center")
    target_sheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=20)
    target_sheet.cell(2, 1, "PNG Nursing Council — provisional details retained beside full-licence details")
    target_sheet.cell(2, 1).font = Font(italic=True, color="45675D")
    target_sheet.cell(2, 1).alignment = Alignment(horizontal="center")

    for column in range(1, SOURCE_COLUMNS + 1):
        copy_cell(source_sheet.cell(HEADER_ROW, column), target_sheet.cell(HEADER_ROW, column))
    target_sheet.cell(HEADER_ROW, 19, "FULL LICENCE YEAR")
    target_sheet.cell(HEADER_ROW, 20, "SOURCE ROW")
    for column in range(1, 21):
        cell = target_sheet.cell(HEADER_ROW, column)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="0B6B50")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def append_source_row(source_sheet, target_sheet, target_row, source_row, parsed_date):
    for column in range(1, SOURCE_COLUMNS + 1):
        copy_cell(source_sheet.cell(source_row, column), target_sheet.cell(target_row, column))
    target_sheet.cell(target_row, FULL_LICENCE_DATE_COLUMN, parsed_date)
    target_sheet.cell(target_row, FULL_LICENCE_DATE_COLUMN).number_format = "dd-mmm-yyyy"
    target_sheet.cell(target_row, 19, parsed_date.year if parsed_date else "")
    target_sheet.cell(target_row, 20, source_row)


def finish_sheet(sheet):
    sheet.freeze_panes = "A5"
    sheet.auto_filter.ref = f"A{HEADER_ROW}:T{sheet.max_row}"
    sheet.row_dimensions[HEADER_ROW].height = 34
    for column in range(1, 21):
        letter = get_column_letter(column)
        if column in (2, 7, 9, 11, 15):
            width = 28
        elif column in (6, 14):
            width = 15
        elif column in (19, 20):
            width = 16
        else:
            width = 14
        sheet.column_dimensions[letter].width = width


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    source_workbook = load_workbook(SOURCE, data_only=True)
    source_sheet = source_workbook[SOURCE_SHEET]

    recent_rows = []
    review_rows = []
    historical_valid_count = 0
    no_full_licence_date_count = 0
    today = date.today()

    for row_number in range(DATA_START_ROW, source_sheet.max_row + 1):
        raw_date = source_sheet.cell(row_number, FULL_LICENCE_DATE_COLUMN).value
        if raw_date in (None, ""):
            no_full_licence_date_count += 1
            continue
        parsed_date = parse_date(raw_date)
        if parsed_date is None:
            review_rows.append((row_number, None, f"Unparseable full-licence date: {raw_date}"))
            continue
        if parsed_date.year < 1990:
            review_rows.append((row_number, parsed_date, "Implausible full-licence year"))
            continue
        if parsed_date.date() > today or parsed_date.year > LATEST_RELIABLE_YEAR:
            review_rows.append((row_number, parsed_date, "Future-dated or later than the latest reliable full-licence year"))
            continue
        if parsed_date.year == LATEST_RELIABLE_YEAR:
            recent_rows.append((row_number, parsed_date))
        else:
            historical_valid_count += 1

    recent_rows.sort(
        key=lambda item: (
            -item[1].toordinal(),
            str(source_sheet.cell(item[0], 11).value or source_sheet.cell(item[0], 2).value or "").casefold(),
        )
    )
    review_rows.sort(key=lambda item: item[0])

    output_workbook = Workbook()
    recent_sheet = output_workbook.active
    recent_sheet.title = f"Recent Full Licence {LATEST_RELIABLE_YEAR}"
    add_common_headers(
        source_sheet,
        recent_sheet,
        f"FULL-LICENCE RECORDS — LATEST RELIABLE YEAR {LATEST_RELIABLE_YEAR}",
    )
    for target_row, (source_row, parsed_date) in enumerate(recent_rows, DATA_START_ROW):
        append_source_row(source_sheet, recent_sheet, target_row, source_row, parsed_date)
    finish_sheet(recent_sheet)

    review_sheet = output_workbook.create_sheet("Full Licence Date Review")
    add_common_headers(
        source_sheet,
        review_sheet,
        "FULL-LICENCE DATE REVIEW — FUTURE OR MALFORMED VALUES",
    )
    review_sheet.cell(HEADER_ROW, 21, "REVIEW REASON")
    review_sheet.cell(HEADER_ROW, 21).font = Font(bold=True, color="FFFFFF")
    review_sheet.cell(HEADER_ROW, 21).fill = PatternFill("solid", fgColor="9C5B00")
    for target_row, (source_row, parsed_date, reason) in enumerate(review_rows, DATA_START_ROW):
        append_source_row(source_sheet, review_sheet, target_row, source_row, parsed_date)
        review_sheet.cell(target_row, 21, reason)
    finish_sheet(review_sheet)
    review_sheet.auto_filter.ref = f"A{HEADER_ROW}:U{review_sheet.max_row}"
    review_sheet.column_dimensions["U"].width = 48

    summary_sheet = output_workbook.create_sheet("Filter Summary", 0)
    summary_sheet.append(["PNG Nursing Council Full-Licence Filter Summary", ""])
    summary_sheet.append(["Source workbook", str(SOURCE)])
    summary_sheet.append(["Source worksheet", SOURCE_SHEET])
    summary_sheet.append(["Full-licence date field", "Column N — ISSUED DATE"])
    summary_sheet.append(["Latest reliable year", LATEST_RELIABLE_YEAR])
    summary_sheet.append(["Recent full-licence rows retained", len(recent_rows)])
    summary_sheet.append(["Historical valid full-licence rows excluded", historical_valid_count])
    summary_sheet.append(["Future/malformed date rows sent to review", len(review_rows)])
    summary_sheet.append(["Rows without a full-licence issued date", no_full_licence_date_count])
    summary_sheet.append(["Sort order", "Full-licence issued date descending, then current name"])
    summary_sheet.column_dimensions["A"].width = 44
    summary_sheet.column_dimensions["B"].width = 90
    summary_sheet["A1"].font = Font(size=15, bold=True, color="FFFFFF")
    summary_sheet["A1"].fill = PatternFill("solid", fgColor="0B6B50")
    summary_sheet["B1"].fill = PatternFill("solid", fgColor="0B6B50")
    for row in range(2, summary_sheet.max_row + 1):
        summary_sheet.cell(row, 1).font = Font(bold=True)

    output_workbook.save(OUTPUT)
    source_workbook.close()
    print({
        "output": str(OUTPUT),
        "recent_year": LATEST_RELIABLE_YEAR,
        "recent_rows": len(recent_rows),
        "review_rows": len(review_rows),
        "historical_rows_excluded": historical_valid_count,
        "no_full_licence_date": no_full_licence_date_count,
    })


if __name__ == "__main__":
    main()
