from rest_framework import status
from rest_framework.exceptions import APIException


class MissingDependency(APIException):
    status_code = status.HTTP_501_NOT_IMPLEMENTED
    default_code = "missing_dependency"

    def __init__(self, package: str):
        super().__init__(
            f"The '{package}' package is required for this export. "
            f"Install it with: pip install {package}"
        )
