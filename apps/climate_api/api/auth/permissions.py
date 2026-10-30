# apps/climate_api/api/permissions.py
from rest_framework.permissions import BasePermission


SUPER_ADMIN_USERNAME = "ECIP-admin"
SUPER_ADMIN_GROUP_NAME = "ECIP Super Admins"
ADMIN_GROUP_NAME = "ECIP Admins"
STAFF_GROUP_NAME = "ECIP Staff"


def is_super_admin(user):
    if not user or not user.is_authenticated:
        return False
    return bool(
        (user.is_superuser and user.username.casefold() == SUPER_ADMIN_USERNAME.casefold())
        or user.groups.filter(name=SUPER_ADMIN_GROUP_NAME).exists()
    )


def is_admin(user):
    return bool(
        user
        and user.is_authenticated
        and user.groups.filter(name=ADMIN_GROUP_NAME).exists()
    )


def user_role(user):
    if is_super_admin(user):
        return "super_admin"
    if is_admin(user):
        return "admin"
    return "staff"


def can_upload(user):
    return is_super_admin(user) or is_admin(user)


class IsAdminOrSuperAdmin(BasePermission):
    """Only application admins can upload or manage uploaded content."""

    def has_permission(self, request, view):
        return can_upload(getattr(request, "user", None))


class IsSuperAdmin(BasePermission):
    """Only ECIP super admins can manage application accounts."""

    def has_permission(self, request, view):
        return is_super_admin(getattr(request, "user", None))


class IsAdminOrStaff(BasePermission):
    """
    Allows authenticated Django staff and superuser accounts to access staff-only
    data routes. Use IsAdminOrSuperAdmin for file upload and layer management.
    """
    def has_permission(self, request, view):
        return bool(
            request.user and 
            request.user.is_authenticated and 
            (request.user.is_staff or request.user.is_superuser)
        )
