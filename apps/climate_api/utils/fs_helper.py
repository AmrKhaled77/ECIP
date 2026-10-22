import logging
from pathlib import Path
import uuid

from django.conf import settings
from django.utils.text import slugify


def get_project_root() -> Path:
    return Path(
        getattr(settings, "BASE_DIR", Path(__file__).parent.parent.parent.parent)
    )


def safe_file_reference(layer):
    raw = str(layer.raster_file_path or "").strip()
    if not raw:
        return ""
    return Path(raw).name


def save_upload(form, project_root: Path):
    """Write the upload to the private backend folder. Returns (path, stored_name)."""
    upload_dir = (
        project_root
        / "uploads"
        / "risk_rasters"
        / "user_uploads"
        / form["sector"]
        / form["subsector"]
        / str(form["year"])
    )
    upload_dir.mkdir(parents=True, exist_ok=True)

    tif_code = Path(form["original_name"]).stem
    stem = slugify(
        f"{form['sector']}_{form['year']}_{tif_code}",
        allow_unicode=True,
    ) or f"{form['sector']}_{form['year']}"
    stored_name = f"{stem}_{uuid.uuid4().hex[:12]}{form['ext']}"
    tif_path = upload_dir / stored_name

    with tif_path.open("wb") as out:
        for chunk in form["tif_file"].chunks():
            out.write(chunk)

    return tif_path, stored_name


def remove_quietly(path: Path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logging.getLogger(__name__).exception("Could not remove raster file %s.", path)


def relative_path(path: Path, root: Path) -> str:
    if path.is_relative_to(root):
        return str(path.relative_to(root)).replace("\\", "/")
    return str(path)
