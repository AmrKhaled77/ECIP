import datetime as dt
import json
import os
import tempfile
from pathlib import Path

from django.http import HttpResponse
from rest_framework.exceptions import NotFound

from ..constants import ITER_CHUNK_SIZE
from ..exceptions import MissingDependency
from .common import attachment_header, build_filename

NUMERIC_VARIABLES = {"year": "i4", "month": "i2", "day": "i2", "hour": "i2", "value": "f8"}
TEXT_VARIABLES = (
    "geography_type", "geography_code", "geography_name_ar", "geography_name_en",
    "variable", "variable_name_ar", "variable_name_en", "scenario_family", "scenario",
    "model_name", "temporal_resolution", "unit", "source", "data_quality",
)
INT_FILL = -9999


def build_netcdf_response(dataset, queryset, limit, filters):
    try:
        import numpy as np
        from netCDF4 import Dataset as NcDataset
    except ImportError:
        raise MissingDependency("netCDF4")

    rows = [dataset.to_row(obj) for obj in queryset[:limit].iterator(chunk_size=ITER_CHUNK_SIZE)]
    if not rows:
        raise NotFound("No records match the selected filters.")

    fd, temp_name = tempfile.mkstemp(prefix="ecip_export_", suffix=".nc")
    os.close(fd)
    try:
        with NcDataset(temp_name, "w", format="NETCDF4") as nc:
            nc.title = "ECIP filtered climate export"
            nc.dataset = dataset.name
            nc.generated_at = dt.datetime.now().isoformat(timespec="seconds")
            nc.filters = json.dumps(filters, ensure_ascii=False)
            nc.createDimension("record", len(rows))

            for key, dtype in NUMERIC_VARIABLES.items():
                fill = float("nan") if dtype == "f8" else INT_FILL
                variable = nc.createVariable(key, dtype, ("record",), fill_value=fill)
                variable[:] = [fill if row[key] is None else row[key] for row in rows]

            for key in TEXT_VARIABLES:
                variable = nc.createVariable(key, str, ("record",))
                variable[:] = np.array([str(row[key] or "") for row in rows], dtype=object)
        payload = Path(temp_name).read_bytes()
    finally:
        Path(temp_name).unlink(missing_ok=True)

    response = HttpResponse(payload, content_type="application/x-netcdf")
    response["Content-Disposition"] = attachment_header(build_filename(dataset.name, "nc"))
    return response
