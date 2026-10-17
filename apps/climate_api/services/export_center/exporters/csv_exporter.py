import csv

from django.http import StreamingHttpResponse

from ..constants import EXPORT_COLUMNS, ITER_CHUNK_SIZE
from ..datasets import row_to_list
from .common import attachment_header, build_filename


class _Echo:
    """File-like object that returns what is written (for streaming)."""
    def write(self, value):
        return value


def build_csv_response(dataset, queryset, limit):
    writer = csv.writer(_Echo())

    def stream():
        yield "﻿"  # BOM so Excel reads Arabic correctly
        yield writer.writerow(EXPORT_COLUMNS)
        for obj in queryset[:limit].iterator(chunk_size=ITER_CHUNK_SIZE):
            yield writer.writerow(row_to_list(dataset.to_row(obj)))

    response = StreamingHttpResponse(stream(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = attachment_header(build_filename(dataset.name, "csv"))
    return response
