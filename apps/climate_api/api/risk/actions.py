# -*- coding: utf-8 -*-
"""
Risk layer admin actions: delete, publish, replace.

Migrated from views_risk_raster_actions.py.
Converted to DRF @api_view / Response to match the new project style.
"""
from __future__ import annotations

import uuid
import logging
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.db import transaction
from django.utils.text import slugify
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response

from apps.climate_api.api.auth.permissions import can_upload, is_super_admin
from apps.climate_api.services.upload_history import record_file_upload, risk_layer_history_row

logger = logging.getLogger(__name__)

# ─────────────────────────── auth ────────────────────────────────────────────

def _user_can_manage(request) -> bool:
    user = getattr(request, "user", None)
    return can_upload(user)


def _forbidden():
    return Response(
        {"ok": False, "message": "غير مسموح. هذا الإجراء يحتاج حساب مدير."},
        status=403,
    )


def _json(ok: bool, message: str, status: int = 200, **extra):
    return Response({"ok": ok, "message": message, **extra}, status=status)


# ─────────────────────────── model lookup ────────────────────────────────────

def _model():
    """Return the risk-layer model class, tolerating minor name variations."""
    for m in apps.get_models():
        if m.__name__.lower() in {"riskgeotifflayer", "riskrasterlayer", "risklayer"}:
            return m
    return None


def _get_layer(layer_id: int):
    """
    Returns (Model, instance).
    (None, None)  → model not found in registry.
    (Model, None) → record does not exist.
    """
    M = _model()
    if M is None:
        return None, None
    try:
        return M, M.objects.get(pk=layer_id)
    except M.DoesNotExist:
        return M, None


def _fields(obj) -> set:
    """Concrete field names for the model instance (used with _set_if_exists)."""
    return {f.name for f in obj._meta.get_fields() if getattr(f, "concrete", False)}


def _set_if_exists(obj, name: str, value, fields: set) -> bool:
    """Set an attribute only when the field exists on the model."""
    if name in fields:
        setattr(obj, name, value)
        return True
    return False


# ─────────────────────────── path helpers ────────────────────────────────────

def _project_root() -> Path:
    base = Path(getattr(settings, "BASE_DIR", Path.cwd()))
    return base.parent if base.name.lower() == "backend" else base


def _backend_root() -> Path:
    return Path(getattr(settings, "BASE_DIR", _project_root() / "backend"))


def _allowed_roots() -> list[Path]:
    root = _project_root()
    backend = _backend_root()
    return [
        backend / "uploads",
        root / "backend" / "uploads",
        root / "public" / "data" / "risk_rasters",
    ]


def _is_inside(path: Path, root: Path) -> bool:
    try:
        p, r = path.resolve(), root.resolve()
        return p == r or r in p.parents
    except Exception:
        return False


def _managed_existing_path_from_raw(raw) -> Path | None:
    """
    Resolve a raw path string to a validated, existing GeoTIFF inside an
    allowed upload directory.  Returns None if validation fails.
    """
    if not raw:
        return None
    raw_text = str(raw).strip().strip('"').strip("'")
    if not raw_text:
        return None
    p = Path(raw_text)
    root, backend = _project_root(), _backend_root()
    candidates = [p] if p.is_absolute() else [root / p, backend / p]
    allowed = _allowed_roots()
    for candidate in candidates:
        try:
            resolved = candidate.resolve(strict=True)
        except Exception:
            continue
        if resolved.is_file() and resolved.suffix.lower() in {".tif", ".tiff"}:
            if any(_is_inside(resolved, a) for a in allowed):
                return resolved
    return None


# ─────────────────────────── file-field introspection ────────────────────────

def _metadata(obj) -> dict:
    meta = getattr(obj, "metadata_json", None)
    return meta if isinstance(meta, dict) else {}


def _existing_file_field(obj):
    """
    Return (field_name, field_value) for the first non-empty Django FileField /
    ImageField found on the model instance, or (None, None) if none exist.
    """
    # Known well-named file fields come first; then scan for FileField/ImageField types.
    known = {"raster_file", "tif_file", "geotiff_file", "file", "raster", "source_file"}
    candidates = []
    for f in obj._meta.get_fields():
        if not getattr(f, "concrete", False):
            continue
        typ = getattr(f, "get_internal_type", lambda: "")()
        if f.name in known or typ in {"FileField", "ImageField"}:
            candidates.append(f.name)
    for name in candidates:
        val = getattr(obj, name, None)
        if val:
            try:
                if getattr(val, "name", ""):
                    return name, val
            except Exception:
                pass
    return None, None


def _resolved_raster_path(obj) -> Path | None:
    """
    Walk every plausible source of a GeoTIFF path on the record—direct
    attributes, metadata_json keys, Django file fields—and return the first
    one that resolves to a real, allowed file on disk.

    Falls back to a glob search in the upload tree using source_file_name.
    """
    raw_values: list[str] = []

    # 1. Direct CharFields / path attributes
    for attr in (
        "raster_file_path", "file_path", "raster_path", "geotiff_path",
        "tif_path", "path", "safe_file_reference",
    ):
        value = getattr(obj, attr, None)
        if value:
            raw_values.append(str(value))

    # 2. metadata_json keys
    for key in (
        "raster_file_path", "raster_rel_path", "backend_tif_path", "file_path",
        "raster_path", "geotiff_path", "tif_path", "path",
    ):
        value = _metadata(obj).get(key)
        if value:
            raw_values.append(str(value))

    # 3. Django FileField / ImageField
    _, val = _existing_file_field(obj)
    if val:
        for attr in ("path", "name"):
            try:
                fval = getattr(val, attr, "")
                if fval:
                    raw_values.append(str(fval))
            except Exception:
                pass

    for raw in raw_values:
        found = _managed_existing_path_from_raw(raw)
        if found:
            return found

    # 4. Glob fallback using source_file_name
    source_name = str(getattr(obj, "source_file_name", "") or "").strip()
    if source_name:
        upload_root = _backend_root() / "uploads" / "risk_rasters"
        if upload_root.exists():
            matches = sorted(
                (m for m in upload_root.rglob(source_name) if m.is_file() and m.suffix.lower() in {".tif", ".tiff"}),
                key=lambda m: m.stat().st_mtime,
                reverse=True,
            )
            if matches:
                return matches[0].resolve()

    return None


def _delete_physical_file(obj) -> bool:
    """
    Delete the GeoTIFF from disk.  Uses _resolved_raster_path as the single
    source of truth for the file location (which already covers FileFields
    internally), so no second pass is needed.
    """
    p = _resolved_raster_path(obj)
    if p and p.exists() and any(_is_inside(p, a) for a in _allowed_roots()):
        try:
            p.unlink()
            return True
        except Exception:
            pass
    return False


# ─────────────────────────── views ───────────────────────────────────────────

@api_view(["DELETE"])
def delete_risk_raster_layer(request, layer_id: int):
    if not _user_can_manage(request):
        return _forbidden()

    M, layer = _get_layer(layer_id)
    if M is None:
        return _json(False, "لم أجد نموذج RiskGeoTIFFLayer في Django.")
    if layer is None:
        return _json(False, "السجل غير موجود بالفعل.", status=404)

    _delete_physical_file(layer)
    layer.delete()
    return _json(
        True,
        f"تم حذف خريطة المخاطر رقم {layer_id} من الكتالوج والملف إن وجد.",
        deleted_id=layer_id,
    )


@api_view(["POST"])
def publish_risk_raster_layer(request, layer_id: int):
    if not is_super_admin(getattr(request, "user", None)):
        return _forbidden()

    M, layer = _get_layer(layer_id)
    if M is None:
        return _json(False, "لم أجد نموذج RiskGeoTIFFLayer في Django.")
    if layer is None:
        return _json(False, "السجل غير موجود.", status=404)

    fields = _fields(layer)
    raster_path = _resolved_raster_path(layer)

    if not raster_path:
        _set_if_exists(layer, "is_active", False, fields)
        meta = _metadata(layer)
        meta["status"] = "missing_file"
        _set_if_exists(layer, "metadata_json", meta, fields)
        layer.save()
        return _json(
            False,
            "لا يمكن نشر هذا السجل لأن ملف GeoTIFF غير موجود في مسارات الرفع المعتمدة. احذفه أو استبدله أولًا.",
            status=400,
            layer_id=layer_id,
        )

    publish_value = str(request.data.get("publish", "true")).lower() not in {"0", "false", "no", "off"}
    _set_if_exists(layer, "is_active", publish_value, fields)
    meta = _metadata(layer)
    meta["status"] = "published" if publish_value else "stored_not_published"
    meta["published_raster_path_checked"] = str(raster_path)
    _set_if_exists(layer, "metadata_json", meta, fields)
    layer.save()

    return _json(
        True,
        "تم نشر الخريطة." if publish_value else "تم إلغاء نشر الخريطة.",
        layer_id=layer_id,
        is_active=publish_value,
        raster_file_exists=True,
        resolved_path=str(raster_path),
    )


@api_view(["POST"])
@parser_classes([MultiPartParser, FormParser])
def replace_risk_raster_layer(request, layer_id: int):
    if not is_super_admin(getattr(request, "user", None)):
        return _forbidden()

    M, layer = _get_layer(layer_id)
    if M is None:
        return _json(False, "لم أجد نموذج RiskGeoTIFFLayer في Django.")
    if layer is None:
        return _json(False, "السجل غير موجود.", status=404)

    upload = next(
        (request.FILES[k] for k in ("tif_file", "file", "raster_file", "geotiff_file", "raster") if k in request.FILES),
        None,
    )
    if upload is None:
        return _json(False, "اختر ملف GeoTIFF للاستبدال.")

    original_name = Path(upload.name).name
    ext = Path(original_name).suffix.lower()
    if ext not in {".tif", ".tiff"}:
        return _json(False, "الملف يجب أن يكون GeoTIFF بامتداد .tif أو .tiff.")

    fields = _fields(layer)
    sector    = str(getattr(layer, "sector_code",    "general") or "general")
    subsector = str(getattr(layer, "subsector_code", "general") or "general")
    year      = str(getattr(layer, "year",           "unknown") or "unknown")

    upload_dir = _backend_root() / "uploads" / "risk_rasters" / "user_uploads" / sector / subsector / year
    upload_dir.mkdir(parents=True, exist_ok=True)

    safe_stem = slugify(Path(original_name).stem, allow_unicode=True) or f"risk_{layer_id}"
    safe_name = f"{safe_stem}_{uuid.uuid4().hex[:12]}{ext}"
    destination = upload_dir / safe_name

    with destination.open("wb") as out:
        for chunk in upload.chunks():
            out.write(chunk)

    old_path = _resolved_raster_path(layer)
    root = _project_root()
    rel_path = (
        str(destination.relative_to(root)).replace("\\", "/")
        if _is_inside(destination, root)
        else str(destination)
    )

    try:
        with transaction.atomic():
            _set_if_exists(layer, "raster_file_path", rel_path, fields)
            _set_if_exists(layer, "source_file_name", original_name, fields)
            _set_if_exists(layer, "preview_url", "", fields)
            _set_if_exists(layer, "is_active", False, fields)

            meta = _metadata(layer)
            meta.update({
                "status": "stored_not_published",
                "replaced_by_action": True,
                "uploaded_by": request.user.get_username(),
                "uploaded_by_name": " ".join(
                    part for part in (request.user.first_name, request.user.last_name) if part
                ),
                "original_file_name": original_name,
                "stored_file_name": safe_name,
                "raster_rel_path": rel_path,
            })
            _set_if_exists(layer, "metadata_json", meta, fields)
            layer.save()
            record_file_upload(
                user=request.user,
                upload_type="risk_geotiff",
                original_filename=original_name,
                stored_filename=safe_name,
                reference_id=layer_id,
                is_replacement=True,
                is_imported=True,
                is_active=True,
                import_metadata={"approval_status": "approved"},
                rows=[risk_layer_history_row(layer)],
            )
    except Exception:
        destination.unlink(missing_ok=True)
        logger.exception("Could not save the replacement raster and upload history.")
        return _json(False, "Could not save the replacement upload history.", status=500)

    # Keep the previous file until both the layer update and history entry commit.
    if old_path and old_path.exists() and any(_is_inside(old_path, allowed) for allowed in _allowed_roots()):
        try:
            old_path.unlink()
        except OSError:
            logger.exception("Could not remove the replaced raster file %s.", old_path)

    return _json(
        True,
        f"تم استبدال الملف للسجل رقم {layer_id}. راجعه ثم انشره عند الحاجة.",
        layer_id=layer_id,
        raster_file_exists=True,
    )
