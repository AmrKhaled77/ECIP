import logging

from django.contrib.auth import authenticate, get_user_model, login, logout, update_session_auth_hash
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.middleware.csrf import get_token
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from .authentication import SessionAuthentication
from .permissions import (
    ADMIN_GROUP_NAME,
    STAFF_GROUP_NAME,
    SUPER_ADMIN_GROUP_NAME,
    SUPER_ADMIN_USERNAME,
    IsSuperAdmin,
    user_role,
)
from apps.climate_api.models import UploadHistory

logger = logging.getLogger(__name__)


def _user_payload(user):
    role = user_role(user)
    return {
        "id": user.pk,
        "username": user.username,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "email": user.email,
        "role": role,
        "can_upload": role in {"admin", "super_admin"},
        "can_manage_users": role == "super_admin",
        "is_active": user.is_active,
        "date_joined": user.date_joined,
    }


@ensure_csrf_cookie
@api_view(["GET"])
@permission_classes([AllowAny])
def csrf_cookie_view(request):
    return Response({"csrfToken": get_token(request._request)})


@api_view(["POST"])
@permission_classes([AllowAny])
def login_view(request):
    try:
        SessionAuthentication().enforce_csrf(request)
    except PermissionDenied as exc:
        return Response({"error": str(exc.detail)}, status=status.HTTP_403_FORBIDDEN)

    username = request.data.get("username")
    password = request.data.get("password")

    if not isinstance(username, str) or not username.strip() or not isinstance(password, str) or not password:
        return Response(
            {"error": "Please provide both username and password."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    user = authenticate(request._request, username=username.strip(), password=password)
    if user is None:
        return Response({"error": "Invalid credentials."}, status=status.HTTP_401_UNAUTHORIZED)
    if not user.is_active:
        return Response({"error": "This user account is inactive."}, status=status.HTTP_403_FORBIDDEN)

    login(request._request, user)
    return Response({"message": "Logged in successfully", "user": _user_payload(user)})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def logout_view(request):
    logout(request._request)
    return Response({"message": "Logged out successfully."})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def current_user_view(request):
    return Response(_user_payload(request.user))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def change_password_view(request):
    current_password = request.data.get("current_password")
    new_password = request.data.get("new_password")
    confirm_password = request.data.get("confirm_password")
    if not all(isinstance(value, str) and value for value in (current_password, new_password, confirm_password)):
        return Response({"error": "Complete all password fields."}, status=status.HTTP_400_BAD_REQUEST)
    if not request.user.check_password(current_password):
        return Response({"error": "Current password is incorrect."}, status=status.HTTP_400_BAD_REQUEST)
    if new_password != confirm_password:
        return Response({"error": "New passwords do not match."}, status=status.HTTP_400_BAD_REQUEST)
    if request.user.check_password(new_password):
        return Response({"error": "Choose a password different from your current password."}, status=status.HTTP_400_BAD_REQUEST)

    try:
        validate_password(new_password, user=request.user)
    except ValidationError as exc:
        return Response({"error": "; ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)

    request.user.set_password(new_password)
    request.user.save(update_fields=["password"])
    update_session_auth_hash(request._request, request.user)
    return Response({"message": "Password changed successfully."})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def upload_history_view(request):
    role = user_role(request.user)
    if role not in {"admin", "super_admin"}:
        return Response({"error": "Upload history is available to administrators only."}, status=status.HTTP_403_FORBIDDEN)

    uploads = UploadHistory.objects.select_related("user").filter(
        Q(is_imported=True) | Q(import_metadata_json__approval_status__in=["pending", "declined"]),
    ).order_by("-uploaded_at", "-pk")
    if role == "admin":
        uploads = uploads.filter(user=request.user)

    try:
        page = max(1, int(request.query_params.get("page", 1)))
    except (TypeError, ValueError):
        page = 1
    page_size = 50
    total = uploads.count()
    pages = (total + page_size - 1) // page_size
    start = (page - 1) * page_size
    items = uploads[start:start + page_size]

    return Response({
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
        "results": [
            {
                "id": item.pk,
                "uploader_username": item.uploader_username,
                "uploader_name": item.uploader_name,
                "uploader_role": item.uploader_role,
                "upload_type": item.upload_type,
                "original_filename": item.original_filename,
                "stored_filename": item.stored_filename,
                "reference_id": item.reference_id,
                "is_replacement": item.is_replacement,
                "rows_imported": item.rows_imported,
                "imported_at": item.imported_at,
                "is_imported": item.is_imported,
                "is_active": item.is_active,
                "approval_status": item.import_metadata_json.get("approval_status", "approved" if item.is_active else "pending"),
            }
            for item in items
        ],
    })


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def upload_history_rows_view(request, upload_id):
    role = user_role(request.user)
    if role not in {"admin", "super_admin"}:
        return Response({"error": "Upload history is available to administrators only."}, status=status.HTTP_403_FORBIDDEN)

    uploads = UploadHistory.objects.filter(pk=upload_id).filter(
        Q(is_imported=True) | Q(import_metadata_json__approval_status="pending"),
    )
    if role == "admin":
        uploads = uploads.filter(user=request.user)
    upload = uploads.first()
    if upload is None:
        return Response({"error": "Upload history record not found."}, status=status.HTTP_404_NOT_FOUND)

    is_pending = (
        not upload.is_imported
        and upload.import_metadata_json.get("approval_status") == "pending"
    )
    if is_pending and role != "super_admin":
        return Response({"error": "Only the super admin can review pending upload data."}, status=status.HTTP_404_NOT_FOUND)

    try:
        page = max(1, int(request.query_params.get("page", 1)))
    except (TypeError, ValueError):
        page = 1
    page_size = 100

    if upload.upload_type == UploadHistory.UploadType.RISK_GEOTIFF:
        columns = [
            ("layer_id", "Layer ID"),
            ("sector_code", "Sector"),
            ("sector_name", "Sector name"),
            ("subsector_code", "Subsector"),
            ("subsector_name", "Subsector name"),
            ("hazard_code", "Hazard"),
            ("hazard_name", "Hazard name"),
            ("year", "Year"),
            ("scenario", "Scenario"),
            ("temporal_resolution", "Resolution"),
            ("source_file_name", "Source file"),
            ("crs", "CRS"),
            ("width", "Width"),
            ("height", "Height"),
            ("raw_min", "Raw minimum"),
            ("raw_max", "Raw maximum"),
            ("raw_mean", "Raw mean"),
            ("scaled_min", "Scaled minimum"),
            ("scaled_max", "Scaled maximum"),
            ("scaled_mean", "Scaled mean"),
        ]
    elif upload.import_metadata_json.get("target") == "historical":
        columns = [
            ("record_id", "Record ID"),
            ("geography_code", "Governorate code"),
            ("geography_name", "Governorate"),
            ("variable_code", "Variable"),
            ("year", "Year"),
            ("month", "Month"),
            ("value", "Value"),
            ("unit", "Unit"),
            ("source", "Source"),
            ("data_mode", "Data mode"),
        ]
    else:
        columns = [
            ("record_id", "Record ID"),
            ("geography_code", "Governorate code"),
            ("geography_name", "Governorate"),
            ("variable_code", "Variable"),
            ("year", "Year"),
            ("month", "Month"),
            ("day", "Day"),
            ("hour", "Hour"),
            ("value", "Value"),
            ("unit", "Unit"),
            ("scenario", "Scenario"),
            ("model_name", "Model"),
            ("ensemble_member", "Ensemble member"),
            ("temporal_resolution", "Resolution"),
            ("source", "Source"),
        ]

    preview_metadata = None
    if is_pending:
        try:
            if upload.upload_type == UploadHistory.UploadType.RISK_GEOTIFF:
                from apps.climate_api.api.risk.upload import pending_risk_upload_history_row

                preview_rows = [{
                    "row_number": 1,
                    **pending_risk_upload_history_row(upload),
                }]
                pending_layer = upload.import_metadata_json.get("pending_risk_layer")
                pending_values = pending_layer.get("values") if isinstance(pending_layer, dict) else None
                risk_metadata = pending_values.get("metadata_json") if isinstance(pending_values, dict) else None
                preview_metadata = risk_metadata if isinstance(risk_metadata, dict) else None
            elif upload.upload_type == UploadHistory.UploadType.CLIMATE_NETCDF:
                from apps.climate_api.api.climate.uploads import preview_pending_netcdf_upload

                preview_columns, preview_rows, preview_metadata = preview_pending_netcdf_upload(upload)
                columns = preview_columns
            else:
                return Response({"error": "This upload type cannot be previewed."}, status=status.HTTP_400_BAD_REQUEST)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_409_CONFLICT)
        except Exception:
            logger.exception("Could not prepare preview for pending upload %s.", upload_id)
            return Response({"error": "Could not prepare the upload preview."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        total = len(preview_rows)
        start = (page - 1) * page_size
        items = preview_rows[start:start + page_size]
        serialized_rows = items
    else:
        rows = upload.rows.all()
        total = rows.count()
        start = (page - 1) * page_size
        items = rows[start:start + page_size]
        serialized_rows = [
            {"row_number": item.row_number, **item.row_data}
            for item in items
        ]

    pages = (total + page_size - 1) // page_size
    return Response({
        "upload": {
            "id": upload.pk,
            "upload_type": upload.upload_type,
            "original_filename": upload.original_filename,
            "uploader_username": upload.uploader_username,
            "uploader_name": upload.uploader_name,
            "rows_imported": upload.rows_imported,
            "imported_at": upload.imported_at,
            "is_replacement": upload.is_replacement,
            "is_pending_approval": is_pending,
            "approval_status": upload.import_metadata_json.get(
                "approval_status", "approved" if upload.is_active else "pending"
            ),
        },
        "columns": [{"key": key, "label": label} for key, label in columns],
        "preview_metadata": preview_metadata,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
        "results": serialized_rows,
    })


@api_view(["GET"])
@permission_classes([IsSuperAdmin])
def upload_history_raster_preview_view(request, upload_id):
    upload = UploadHistory.objects.filter(
        pk=upload_id,
        upload_type=UploadHistory.UploadType.RISK_GEOTIFF,
        is_imported=False,
        import_metadata_json__approval_status="pending",
    ).first()
    if upload is None:
        return Response({"error": "Pending risk upload not found."}, status=status.HTTP_404_NOT_FOUND)

    from apps.climate_api.api.risk.upload import pending_risk_upload_preview_image

    return pending_risk_upload_preview_image(upload)


@api_view(["POST"])
@permission_classes([IsSuperAdmin])
def approve_upload_view(request, upload_id):
    try:
        with transaction.atomic():
            upload = UploadHistory.objects.select_for_update().filter(pk=upload_id).first()
            if upload is None:
                return Response({"error": "Upload not found."}, status=status.HTTP_404_NOT_FOUND)
            if upload.is_active or upload.import_metadata_json.get("approval_status") != "pending":
                return Response({"error": "This upload is not awaiting approval."}, status=status.HTTP_400_BAD_REQUEST)

            if upload.upload_type == UploadHistory.UploadType.RISK_GEOTIFF:
                from apps.climate_api.api.risk.upload import approve_pending_risk_upload

                layer = approve_pending_risk_upload(upload, request.user)
                result = {"layer_id": layer.pk}
            elif upload.upload_type == UploadHistory.UploadType.CLIMATE_NETCDF:
                from apps.climate_api.api.climate.uploads import approve_pending_netcdf_upload

                result = approve_pending_netcdf_upload(upload, request.user)
            else:
                return Response({"error": "This upload type cannot be approved."}, status=status.HTTP_400_BAD_REQUEST)

            upload.refresh_from_db()
            if not upload.is_active:
                return Response({"error": "The upload did not become active after approval."}, status=status.HTTP_409_CONFLICT)
    except ValueError as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    except Exception:
        logger.exception("Could not approve upload %s.", upload_id)
        return Response({"error": "Could not approve this upload."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    return Response({
        "message": "Upload approved and activated.",
        "upload_id": upload.pk,
        "is_active": upload.is_active,
        **result,
    })


@api_view(["POST"])
@permission_classes([IsSuperAdmin])
def decline_upload_view(request, upload_id):
    with transaction.atomic():
        upload = UploadHistory.objects.select_for_update().filter(pk=upload_id).first()
        if upload is None:
            return Response({"error": "Upload not found."}, status=status.HTTP_404_NOT_FOUND)
        if upload.is_active or upload.import_metadata_json.get("approval_status") != "pending":
            return Response({"error": "This upload is not awaiting approval."}, status=status.HTTP_400_BAD_REQUEST)

        upload.is_active = False
        upload.import_metadata_json = {
            **upload.import_metadata_json,
            "approval_status": "declined",
            "declined_by": request.user.get_username(),
            "declined_at": timezone.now().isoformat(),
        }
        upload.save(update_fields=["is_active", "import_metadata_json"])

    return Response({
        "message": "Upload declined.",
        "upload_id": upload.pk,
        "is_active": upload.is_active,
        "approval_status": "declined",
    })


@api_view(["GET", "POST"])
@permission_classes([IsSuperAdmin])
def user_accounts_view(request):
    User = get_user_model()
    groups = {
        "super_admin": Group.objects.get_or_create(name=SUPER_ADMIN_GROUP_NAME)[0],
        "admin": Group.objects.get_or_create(name=ADMIN_GROUP_NAME)[0],
        "staff": Group.objects.get_or_create(name=STAFF_GROUP_NAME)[0],
    }

    if request.method == "GET":
        users = User.objects.exclude(is_superuser=True).exclude(
            username__iexact=SUPER_ADMIN_USERNAME
        ).order_by("username")
        return Response([
            {
                "id": user.pk,
                "username": user.username,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "email": user.email,
                "role": user_role(user),
                "is_active": user.is_active,
                "date_joined": user.date_joined,
            }
            for user in users
        ])

    username = request.data.get("username")
    password = request.data.get("password")
    email = request.data.get("email", "")
    first_name = request.data.get("first_name", "")
    last_name = request.data.get("last_name", "")
    role = request.data.get("role")
    if not isinstance(username, str) or not username.strip():
        return Response({"error": "Username is required."}, status=status.HTTP_400_BAD_REQUEST)
    if username.strip().casefold() == SUPER_ADMIN_USERNAME.casefold():
        return Response({"error": "This username is reserved."}, status=status.HTTP_400_BAD_REQUEST)
    if not isinstance(password, str) or not password:
        return Response({"error": "Password is required."}, status=status.HTTP_400_BAD_REQUEST)
    if not isinstance(email, str) or not email.strip():
        return Response({"error": "Email is required."}, status=status.HTTP_400_BAD_REQUEST)
    if not isinstance(first_name, str) or not first_name.strip():
        return Response({"error": "First name is required."}, status=status.HTTP_400_BAD_REQUEST)
    if not isinstance(last_name, str) or not last_name.strip():
        return Response({"error": "Last name is required."}, status=status.HTTP_400_BAD_REQUEST)
    if not isinstance(role, str) or role not in groups:
        return Response({"error": "Role must be super_admin, admin or staff."}, status=status.HTTP_400_BAD_REQUEST)

    username = username.strip()
    email = email.strip()
    first_name = first_name.strip()
    last_name = last_name.strip()
    try:
        for field_name, value in (
            ("username", username),
            ("first_name", first_name),
            ("last_name", last_name),
            ("email", email),
        ):
            User._meta.get_field(field_name).clean(value, None)
    except ValidationError as exc:
        return Response({"error": "; ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
    if User.objects.filter(username__iexact=username).exists():
        return Response({"error": "A user with this username already exists."}, status=status.HTTP_400_BAD_REQUEST)
    try:
        validate_password(password)
    except ValidationError as exc:
        return Response({"error": "; ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)

    try:
        with transaction.atomic():
            user = User.objects.create_user(
                username=username,
                email=email,
                first_name=first_name,
                last_name=last_name,
                password=password,
            )
            user.is_staff = role in {"admin", "super_admin"}
            user.save(update_fields=["is_staff"])
            user.groups.add(groups[role])
    except IntegrityError:
        return Response({"error": "A user with this username already exists."}, status=status.HTTP_400_BAD_REQUEST)

    role_label = {"super_admin": "Super Admin", "admin": "Admin", "staff": "Staff"}[role]
    return Response(
        {"message": f"{role_label} user created successfully.", "user": _user_payload(user)},
        status=status.HTTP_201_CREATED,
    )


@api_view(["PATCH"])
@permission_classes([IsSuperAdmin])
def update_user_status_view(request, user_id):
    User = get_user_model()
    is_active = request.data.get("is_active")
    if not isinstance(is_active, bool):
        return Response({"error": "is_active must be true or false."}, status=status.HTTP_400_BAD_REQUEST)

    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        return Response({"error": "User not found."}, status=status.HTTP_404_NOT_FOUND)
    if user.is_superuser or user.username.casefold() == SUPER_ADMIN_USERNAME.casefold():
        return Response({"error": "The super admin account cannot be deactivated here."}, status=status.HTTP_400_BAD_REQUEST)

    user.is_active = is_active
    user.save(update_fields=["is_active"])
    return Response({"message": "User status updated.", "user": _user_payload(user)})
