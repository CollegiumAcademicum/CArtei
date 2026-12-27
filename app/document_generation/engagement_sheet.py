"""Blank engagement sheet for one AG as .xlsx, laid out like the Clustersprechenden's
template: the members' usernames, one column per rating, a comment. A stopgap until
the engagement checks run in CArtei (Abfragen)."""
import io
import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

# (heading, fill, column width), colours and order as in the template
_COLUMNS = (
    ("Intranet", "8EA9DB", 36), ("aktiv", "A9D08E", 23), ("nicht ausreichend", "DBDE16", 24),
    ("im Gespräch", "FFD966", 25), ("inaktiv", "FC6060", 29), ("Kommentar", None, 40),
)
_GRID = Border(*[Side(style="thin")] * 4)


def generate_engagement_sheet(cn: str, usernames: list[str]) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = re.sub(r"[\[\]:*?/\\]", "_", cn)[:31]  # Excel's rules for sheet names
    sheet.append([f"Engagement {cn}: bitte ausfüllen und an die Clustersprechenden schicken."])
    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(_COLUMNS))
    sheet["A1"].font = Font(bold=True)
    sheet.append([heading for heading, _, _ in _COLUMNS])
    for cell, (_, fill, width) in zip(sheet[2], _COLUMNS):
        cell.font = Font(bold=True)
        if fill:
            cell.fill = PatternFill("solid", fgColor=fill)
        sheet.column_dimensions[cell.column_letter].width = width
    for username in usernames:
        safe = f"'{username}" if username[:1] in ("=", "+", "-", "@", "\t", "\r") else username
        sheet.append([safe])
    for row in sheet.iter_rows(min_row=2, max_col=len(_COLUMNS)):
        for cell in row:
            cell.border = _GRID
            cell.alignment = Alignment(vertical="center", wrap_text=cell.column == len(_COLUMNS))
    sheet.freeze_panes = "B3"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
