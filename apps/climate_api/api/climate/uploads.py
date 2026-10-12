"""NetCDF upload: upload-netcdf/ (+ shared upload helpers)."""
import os
import uuid
from pathlib import Path as _Path

import xarray as xr
from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.text import get_valid_filename
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response

UPLOAD_DIR = os.path.join(settings.BASE_DIR, "uploads")
MAX_UPLOAD_SIZE = int(os.environ.get("ECIP_MAX_UPLOAD_SIZE", 25 * 1024 * 1024))

if not os.path.exists(UPLOAD_DIR):
    os.makedirs(UPLOAD_DIR)


upload_storage = FileSystemStorage(location=UPLOAD_DIR)


def _validate_uploaded_file(uploaded_file, allowed_extensions, allowed_magic=None):
    suffix = _Path(uploaded_file.name).suffix.lower()
    if suffix not in allowed_extensions:
        return f"Only {', '.join(sorted(allowed_extensions))} files are allowed."

    if uploaded_file.size > MAX_UPLOAD_SIZE:
        size_mb = MAX_UPLOAD_SIZE // (1024 * 1024)
        return f"File is too large. Maximum allowed size is {size_mb} MB."

    if allowed_magic:
        header = uploaded_file.read(8)
        uploaded_file.seek(0)
        if not any(header.startswith(signature) for signature in allowed_magic):
            return "File content does not match the expected format."

    return None


def _safe_upload_name(original_name):
    suffix = _Path(original_name).suffix.lower()
    stem = get_valid_filename(_Path(original_name).stem)[:80] or "upload"
    return f"{stem}-{uuid.uuid4().hex}{suffix}"

@api_view(["POST"])
# @permission_classes([IsAdminUser])
def upload_netcdf(request):
    uploaded_file = request.FILES.get("file")

    if not uploaded_file:
        return Response({"error": "No file uploaded"}, status=400)

    validation_error = _validate_uploaded_file(
        uploaded_file,
        {".nc", ".nc4", ".cdf"},
        allowed_magic=(b"CDF", b"\x89HDF"),
    )
    if validation_error:
        return Response({"error": validation_error}, status=400)

    safe_name = _safe_upload_name(uploaded_file.name)
    saved_name = upload_storage.save(safe_name, uploaded_file)
    file_path = upload_storage.path(saved_name)

    try:
        with xr.open_dataset(file_path) as ds:
            variables = list(ds.data_vars.keys())
            dimensions = dict(ds.sizes)
            coordinates = list(ds.coords.keys())

        return Response({
            "status": "success",
            "filename": saved_name,
            "original_filename": uploaded_file.name,
            "variables": variables,
            "dimensions": dimensions,
            "coordinates": coordinates,
        })

    except Exception as e:
        upload_storage.delete(saved_name)
        return Response({
            "status": "error",
            "message": str(e)
        }, status=500)
