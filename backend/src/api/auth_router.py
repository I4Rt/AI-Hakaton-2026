from typing import Annotated

from fastapi import APIRouter, Depends, Response

from src.api.auth import AUTH_COOKIE_NAME
from src.depends import get_auth_service
from src.dto.auth_dto import LoginDTO, LoginResponseDTO
from src.env_container import env_config
from src.services.auth_service import AuthService


auth_router = APIRouter(prefix='/auth', tags=['Авторизация'])


@auth_router.post('/login')
def login(
    credentials: LoginDTO,
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> LoginResponseDTO:
    token = service.login(credentials)
    response.set_cookie(
        key=AUTH_COOKIE_NAME,
        value=token,
        max_age=env_config.jwt_ttl_seconds,
        httponly=True,
        secure=env_config.jwt_cookie_secure,
        samesite='strict',
    )
    response.headers['Cache-Control'] = 'no-store'
    return LoginResponseDTO(route='/auth/login', success=True, username=credentials.username)
