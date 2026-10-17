import datetime as dt
import io
import json

from django.db import connection
from django.http import HttpResponse

from ..constants import EXPORT_COLUMNS, ITER_CHUNK_SIZE
from ..datasets import row_to_list
from ..exceptions import MissingDependency
from .common import attachment_header, build_filename

XLSX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def build_excel_response(dataset, queryset, limit, filters):
    try:
        from openpyxl import Workbook
        from openpyxl.cell import WriteOnlyCell
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError:
        raise MissingDependency("openpyxl")

    workbook = Workbook(write_only=True)  # streams rows, low memory
    sheet = workbook.create_sheet("ECIP Export")
    sheet.freeze_panes = "A2"
    for index in range(1, len(EXPORT_COLUMNS) + 1):
        sheet.column_dimensions[get_column_letter(index)].width = 18

    header = []
    for name in EXPORT_COLUMNS:
        cell = WriteOnlyCell(sheet, value=name)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="0F766E")
        cell.alignment = Alignment(horizontal="center")
        header.append(cell)
    sheet.append(header)

    for obj in queryset[:limit].iterator(chunk_size=ITER_CHUNK_SIZE):
        sheet.append(row_to_list(dataset.to_row(obj)))

    meta = workbook.create_sheet("Metadata")
    for item in (
        ("Item", "Value"),
        ("Dataset", dataset.name),
        ("Filters", json.dumps(filters, ensure_ascii=False)),
        ("Row limit", limit),
        ("Database engine", connection.vendor),
        ("Generated at", dt.datetime.now().isoformat(timespec="seconds")),
    ):
        meta.append(item)

    buffer = io.BytesIO()
    workbook.save(buffer)
    response = HttpResponse(buffer.getvalue(), content_type=XLSX_CONTENT_TYPE)
    response["Content-Disposition"] = attachment_header(build_filename(dataset.name, "xlsx"))
    return response
