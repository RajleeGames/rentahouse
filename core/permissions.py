# core/permissions.py

from rest_framework.permissions import BasePermission, SAFE_METHODS

class IsLandlord(BasePermission):
    """
    Allows access only to authenticated users whose role == 'landlord'.
    """
    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == 'landlord'
        )


class IsRenter(BasePermission):
    """
    Allows access only to authenticated users whose role == 'renter'.
    """
    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == 'renter'
        )


class IsOwnerOrReadOnly(BasePermission):
    """
    - Any authenticated user can read (GET) images.
    - Only landlords can create (POST) images.
    """
    def has_permission(self, request, view):
        # Must be logged in
        if not request.user or not request.user.is_authenticated:
            return False

        # Safe methods (GET, HEAD, OPTIONS) allowed for any authenticated user
        if request.method in SAFE_METHODS:
            return True

        # Non-safe (POST) allowed only for landlords
        return request.user.role == 'landlord'
