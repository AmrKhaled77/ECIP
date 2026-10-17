import datetime as dt

from django.utils.http import content_disposition_header


def build_filename(dataset_name: str, extension: str) -> str:
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
    return f"ECIP_{dataset_name}_{stamp}.{extension}"


def attachment_header(filename: str) -> str:
    return content_disposition_header(as_attachment=True, filename=filename)
