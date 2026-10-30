from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.middleware.csrf import get_token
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
    SUPER_ADMIN_USERNAME,
    IsSuperAdmin,
    user_role,
)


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


@api_view(["GET", "POST"])
@permission_classes([IsSuperAdmin])
def user_accounts_view(request):
    User = get_user_model()
    groups = {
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
        return Response({"error": "Role must be admin or staff."}, status=status.HTTP_400_BAD_REQUEST)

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
            user.is_staff = role == "admin"
            user.save(update_fields=["is_staff"])
            user.groups.add(groups[role])
    except IntegrityError:
        return Response({"error": "A user with this username already exists."}, status=status.HTTP_400_BAD_REQUEST)

    return Response(
        {"message": f"{role.title()} user created successfully.", "user": _user_payload(user)},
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
