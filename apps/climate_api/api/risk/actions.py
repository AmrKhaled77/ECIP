# -*- coding: utf-8 -*-
"""
Risk layer admin actions: delete, publish, replace.

Migrated from views_risk_raster_actions.py.
Converted to DRF @api_view / Response to match the new project style.
"""
from __future__ import annotations

import uuid
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.utils.text import slugify
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response


# ── auth helpers ─────────────────────────────────────────────────────────────

def _user_can_manage(request) -> bool:
    user = getattr(request, "user", None)
    return bool(user and user.is_authenticated and (user.is_staff or user.is_superuser))


def _forbidden():
    return Response(
        {"ok": False, "message": "غير مسموح. هذا الإجراء يحتاج حساب مدير."},
        status=403,
    )


def _json(ok: bool, message: str, status: int = 200, **extra):
    return Response({"ok": ok, "message": message, **extra}, status=status)


# ── model lookup ─────────────────────────────────────────────────────────────

def _model():
    """Find the risk layer model regardless of exact class name."""
    for m in apps.get_models():
        if m.__name__.lower() in {"riskgeotifflayer", "riskrasterlayer", "risklayer"}:
            return m
    return None


def _fields(obj) -> set:
    return {f.name for f in obj._meta.get_fields() if getattr(f, "concrete", False)}


def _get_layer(layer_id: int):
    """
    Returns (Model, instance).
    (None, None)  → model not found in Django app registry.
    (Model, None) → record does not exist.
    """
    M = _model()
    if M is None:
        return None, None
    try:
        return M, M.objects.get(pk=layer_id)
    except M.DoesNotExist:
        return M, None


# ── path helpers ─────────────────────────────────────────────────────────────

def _project_root() -> Path:
    base = Path(getattr(settings, "BASE_DIR", Path.cwd()))
    return base.parent if base.name.lower() == "backend" else base


def _backend_root() -> Path:
    return Path(getattr(settings, "BASE_DIR", _project_root() / "backend"))


def _is_inside(path: Path, root: Path) -> bool:
    try:
        p = path.resolve()
        r = root.resolve()
        return p == r or r in p.parents
    except Exception:
        return False


def _allowed_roots() -> list[Path]:
    root = _project_root()
    backend = _backend_root()
    return [
        backend / "uploads",
        root / "backend" / "uploads",
        root / "public" / "data" / "risk_rasters",
    ]


def _managed_existing_path_from_raw(raw) -> Path | None:
    if not raw:
        return None
    root = _project_root()
    backend = _backend_root()
    raw_text = str(raw).strip().strip('"').strip("'")
    if not raw_text:
        return None
    p = Path(raw_text)
    candidates = [p] if p.is_absolute() else [root / p, backend / p]
    for candidate in candidates:
        try:
            resolved = candidate.resolve(strict=True)
        except Exception:
            continue
        if not resolved.is_file():
            continue
        if resolved.suffix.lower() not in {".tif", ".tiff"}:
            continue
        if any(_is_inside(resolved, allowed) for allowed in _allowed_roots()):
            return resolved
    return None


# ── file-field introspection ─────────────────────────────────────────────────

def _metadata(obj) -> dict:
    meta = getattr(obj, "metadata_json", None)
    return meta if isinstance(meta, dict) else {}


def _file_field_names(obj) -> list[str]:
    names = []
    for f in obj._meta.get_fields():
        if not getattr(f, "concrete", False):
            continue
        typ = getattr(f, "get_internal_type", lambda: "")()
        if typ in {"FileField", "ImageField"} or f.name in {
            "raster_file", "tif_file", "geotiff_file", "file", "raster", "source_file"
        }:
            names.append(f.name)
    return names


def _existing_file_field(obj):
    for name in _file_field_names(obj):
        val = getattr(obj, name, None)
        if not val:
            continue
        try:
            if getattr(val, "name", ""):
                return name, val
        except Exception:
            pass
    return None, None


def _resolved_raster_path(obj) -> Path | None:
    """Resolve the real GeoTIFF path for both current and older ECIP records."""
    raw_values = []

    for attr in (
        "raster_file_path", "file_path", "raster_path", "geotiff_path",
        "tif_path", "path", "safe_file_reference",
    ):
        value = getattr(obj, attr, None)
        if value:
            raw_values.append(str(value))

    meta = _metadata(obj)
    for key in (
        "raster_file_path", "raster_rel_path", "backend_tif_path", "file_path",
        "raster_path", "geotiff_path", "tif_path", "path",
    ):
        value = meta.get(key)
        if value:
            raw_values.append(str(value))

    name, val = _existing_file_field(obj)
    if name and val:
        for attr in ("path", "name"):
            try:
                value = getattr(val, attr, "")
                if value:
                    raw_values.append(str(value))
            except Exception:
                pass

    for raw in raw_values:
        found = _managed_existing_path_from_raw(raw)
        if found:
            return found

    # Fallback: search upload tree by original source_file_name
    source_name = str(getattr(obj, "source_file_name", "") or "").strip()
    if source_name:
        upload_root = _backend_root() / "uploads" / "risk_rasters"
        if upload_root.exists():
            matches = list(upload_root.rglob(source_name))
            if matches:
                matches.sort(key=lambda p: p.stat().st_mtime, reverse=True)
                for m in matches:
                    if m.is_file() and m.suffix.lower() in {".tif", ".tiff"}:
                        return m.resolve()

    return None


def _delete_physical_file(obj) -> bool:
    deleted = False
    p = _resolved_raster_path(obj)
    if p and p.exists() and any(_is_inside(p, allowed) for allowed in _allowed_roots()):
        try:
            p.unlink()
            deleted = True
        except Exception:
            pass

    name, val = _existing_file_field(obj)
    if name and val:
        try:
            val.delete(save=False)
            deleted = True
        except Exception:
            try:
                fp = Path(getattr(val, "path", ""))
                if fp.exists() and any(_is_inside(fp, allowed) for allowed in _allowed_roots()):
                    fp.unlink()
                    deleted = True
            except Exception:
                pass
    return deleted


def _set_if_exists(obj, name: str, value, fields: set) -> bool:
    if name in fields:
        setattr(obj, name, value)
        return True
    return False


# ── views ─────────────────────────────────────────────────────────────────────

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
    if not _user_can_manage(request):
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
        "تم نشر الخريطة على الخريطة." if publish_value else "تم إلغاء نشر الخريطة.",
        layer_id=layer_id,
        is_active=publish_value,
        raster_file_exists=True,
        resolved_path=str(raster_path),
    )


@api_view(["POST"])
@parser_classes([MultiPartParser, FormParser])
def replace_risk_raster_layer(request, layer_id: int):
    if not _user_can_manage(request):
        return _forbidden()

    M, layer = _get_layer(layer_id)
    if M is None:
        return _json(False, "لم أجد نموذج RiskGeoTIFFLayer في Django.")
    if layer is None:
        return _json(False, "السجل غير موجود.", status=404)

    upload = None
    for key in ("tif_file", "file", "raster_file", "geotiff_file", "raster"):
        if key in request.FILES:
            upload = request.FILES[key]
            break
    if upload is None:
        return _json(False, "اختر ملف GeoTIFF للاستبدال.")

    original_name = Path(upload.name).name
    ext = Path(original_name).suffix.lower()
    if ext not in {".tif", ".tiff"}:
        return _json(False, "الملف يجب أن يكون GeoTIFF بامتداد .tif أو .tiff.")

    fields = _fields(layer)
    sector = str(getattr(layer, "sector_code", "general") or "general")
    subsector = str(getattr(layer, "subsector_code", "general") or "general")
    year = str(getattr(layer, "year", "unknown") or "unknown")
    upload_dir = (
        _backend_root() / "uploads" / "risk_rasters" / "user_uploads"
        / sector / subsector / year
    )
    upload_dir.mkdir(parents=True, exist_ok=True)

    safe_stem = slugify(Path(original_name).stem, allow_unicode=True) or f"risk_{layer_id}"
    safe_name = f"{safe_stem}_{uuid.uuid4().hex[:12]}{ext}"
    destination = upload_dir / safe_name

    with destination.open("wb") as out:
        for chunk in upload.chunks():
            out.write(chunk)

    # Remove old physical file
    old_path = _resolved_raster_path(layer)
    if old_path and old_path.exists() and any(_is_inside(old_path, allowed) for allowed in _allowed_roots()):
        try:
            old_path.unlink()
        except Exception:
            pass

    root = _project_root()
    rel_path = (
        str(destination.relative_to(root)).replace("\\", "/")
        if _is_inside(destination, root)
        else str(destination)
    )

    _set_if_exists(layer, "raster_file_path", rel_path, fields)
    _set_if_exists(layer, "source_file_name", original_name, fields)
    _set_if_exists(layer, "preview_url", "", fields)
    _set_if_exists(layer, "is_active", False, fields)

    meta = _metadata(layer)
    meta.update({
        "status": "stored_not_published",
        "replaced_by_action": True,
        "original_file_name": original_name,
        "stored_file_name": safe_name,
        "raster_rel_path": rel_path,
    })
    _set_if_exists(layer, "metadata_json", meta, fields)
    layer.save()

    return _json(
        True,
        f"تم استبدال الملف للسجل رقم {layer_id}. راجعه ثم انشره عند الحاجة.",
        layer_id=layer_id,
        raster_file_exists=True,
    )
