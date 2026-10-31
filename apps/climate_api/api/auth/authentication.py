from rest_framework.authentication import SessionAuthentication as DRFSessionAuthentication


class SessionAuthentication(DRFSessionAuthentication):
    """Use Django sessions and return 401 for unauthenticated API requests."""

    def authenticate_header(self, request):
        return "Session"
