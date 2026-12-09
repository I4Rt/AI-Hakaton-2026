from typing import Annotated

from fastapi import Depends, Security
from fastapi.security import APIKeyCookie

from src.depends import get_auth_service
from src.services.auth_service import AuthService


AUTH_COOKIE_NAME = 'access_token'
_auth_cookie = APIKeyCookie(name=AUTH_COOKIE_NAME, auto_error=False)


def get_current_user(
    token: Annotated[str | None, Security(_auth_cookie)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> str:
    return service.require_admin(token)
