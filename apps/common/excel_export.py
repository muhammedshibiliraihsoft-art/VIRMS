"""Shared openpyxl workbook generator for VIRMS reports and Investor statements."""

from decimal import Decimal, InvalidOperation
from io import BytesIO
import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


_FORMULA_PREFIX_RE = re.compile(r"^[=+\-@\t\r]")
_NUMERIC_RE = re.compile(r"^-?\d+(?:\.\d+)?$")


def _safe_cell_value(raw_value, col_format: str = "text"):
    if raw_value is None or raw_value == "":
        return ""
    if col_format in ("currency", "number", "percent"):
        text = str(raw_value).strip()
        if _NUMERIC_RE.match(text):
            try:
                num = Decimal(text)
                return float(num) if col_format != "number" or "." in text else int(num)
            except (InvalidOperation, ValueError):
                pass
    text = str(raw_value)
    if _FORMULA_PREFIX_RE.match(text) and not _NUMERIC_RE.match(text):
        return f"'{text}"
    return text


def _sanitize_sheet_title(raw_title: str, existing: set[str]) -> str:
    cleaned = re.sub(r"[\\/*?:\[\]]", " ", (raw_title or "Report")).strip() or "Report"
    candidate = cleaned[:31]
    suffix = 2
    while candidate in existing:
        tag = f" ({suffix})"
        candidate = f"{cleaned[:31 - len(tag)]}{tag}"
        suffix += 1
    existing.add(candidate)
    return candidate


def build_excel_workbook(
    *,
    title: str,
    subtitle: str = "",
    company_name: str = "VIRMS",
    metadata: list[dict] | None = None,
    kpis: list[dict] | None = None,
    sections: list[dict] | None = None,
) -> bytes:
    """Build a styled multi-sheet Excel (.xlsx) workbook and return raw bytes."""
    wb = Workbook()
    default_ws = wb.active
    used_titles: set[str] = set()

    header_fill = PatternFill(start_color="18181B", end_color="18181B", fill_type="solid")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    title_font = Font(name="Calibri", size=14, bold=True, color="111827")
    subtitle_font = Font(name="Calibri", size=10, color="4B5563")
    label_font = Font(name="Calibri", size=10, bold=True, color="374151")
    body_font = Font(name="Calibri", size=10, color="111827")
    total_fill = PatternFill(start_color="F3F4F6", end_color="F3F4F6", fill_type="solid")
    total_font = Font(name="Calibri", size=10, bold=True, color="111827")
    thin_border = Border(
        bottom=Side(style="thin", color="E5E7EB"),
    )

    sections = sections or []
    if not sections:
        sections = [{"title": title, "columns": [], "rows": []}]

    for idx, section in enumerate(sections):
        ws = default_ws if idx == 0 else wb.create_sheet()
        ws.title = _sanitize_sheet_title(section.get("title") or title, used_titles)
        ws.views.sheetView[0].showGridLines = True

        row_cursor = 1
        ws.cell(row=row_cursor, column=1, value=f"{company_name} — {title}").font = title_font
        row_cursor += 1
        sec_sub = section.get("subtitle") or subtitle
        if sec_sub:
            ws.cell(row=row_cursor, column=1, value=sec_sub).font = subtitle_font
            row_cursor += 1

        if idx == 0 and metadata:
            row_cursor += 1
            for meta in metadata:
                c1 = ws.cell(row=row_cursor, column=1, value=str(meta.get("label", "")))
                c1.font = label_font
                c2 = ws.cell(row=row_cursor, column=2, value=_safe_cell_value(meta.get("value", "")))
                c2.font = body_font
                row_cursor += 1

        if idx == 0 and kpis:
            row_cursor += 1
            for kpi in kpis:
                c1 = ws.cell(row=row_cursor, column=1, value=str(kpi.get("label", "")))
                c1.font = label_font
                c2 = ws.cell(row=row_cursor, column=2, value=_safe_cell_value(kpi.get("value", "")))
                c2.font = total_font
                row_cursor += 1

        row_cursor += 1
        columns = section.get("columns") or []
        rows = section.get("rows") or []
        totals = section.get("totals")

        for col_idx, col in enumerate(columns, start=1):
            cell = ws.cell(row=row_cursor, column=col_idx, value=str(col.get("label", col.get("key", ""))))
            cell.fill = header_fill
            cell.font = header_font
            align_val = col.get("align", "left")
            cell.alignment = Alignment(horizontal=align_val, vertical="center")
        if columns:
            ws.freeze_panes = ws.cell(row=row_cursor + 1, column=1)
            row_cursor += 1

        for data_row in rows:
            for col_idx, col in enumerate(columns, start=1):
                key = col["key"]
                fmt = col.get("format", "text")
                align_val = col.get("align") or ("right" if fmt in ("currency", "number", "percent") else "left")
                val = _safe_cell_value(data_row.get(key), fmt)
                cell = ws.cell(row=row_cursor, column=col_idx, value=val)
                cell.font = body_font
                cell.border = thin_border
                cell.alignment = Alignment(horizontal=align_val, vertical="center")
                if fmt == "currency" and isinstance(val, (int, float)):
                    cell.number_format = "#,##0.00"
                elif fmt == "percent" and isinstance(val, (int, float)):
                    cell.number_format = "0.00"
            row_cursor += 1

        if totals and columns:
            for col_idx, col in enumerate(columns, start=1):
                key = col["key"]
                fmt = col.get("format", "text")
                align_val = col.get("align") or ("right" if fmt in ("currency", "number", "percent") else "left")
                val = _safe_cell_value(totals.get(key, ""), fmt)
                cell = ws.cell(row=row_cursor, column=col_idx, value=val)
                cell.fill = total_fill
                cell.font = total_font
                cell.alignment = Alignment(horizontal=align_val, vertical="center")
                if fmt == "currency" and isinstance(val, (int, float)):
                    cell.number_format = "#,##0.00"

        for col_idx in range(1, max(len(columns), 2) + 1):
            col_letter = get_column_letter(col_idx)
            max_len = 12
            for cell in ws[col_letter]:
                if cell.value is not None:
                    max_len = max(max_len, min(48, len(str(cell.value)) + 3))
            ws.column_dimensions[col_letter].width = max_len

    output = BytesIO()
    wb.save(output)
    return output.getvalue()
