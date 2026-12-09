"""Зависимости аутентификации и авторизации (HTTP Basic).

Проверки вынесены из роутеров в отдельные зависимости и подключаются
через `Depends`, чтобы в обработчиках оставалась только валидация и вызов сервиса.
"""

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from src.depends import get_data_service
from src.services.data_service import DataService
from src.dto.user_dto import UserDTO
from src.tools.user_role import UserRole

basic_security = HTTPBasic()

def get_current_user(
    credentials:  HTTPBasicCredentials = Depends(basic_security),
    data_service: DataService          = Depends(get_data_service)
) -> UserDTO:
    try:
        return data_service.authenticate_user(
            credentials.username,
            credentials.password
        )
    except DataService.AuthenticationException as e:
        raise HTTPException(
            status_code = status.HTTP_401_UNAUTHORIZED,
            detail      = str(e),
            headers     = {'WWW-Authenticate': 'Basic'}
        )

def require_role(*roles: UserRole):
    """Пропускает только пользователей с одной из перечисленных ролей.

    Без аргументов — достаточно любой успешной аутентификации.
    """
    def role_checker(
        current_user: UserDTO = Depends(get_current_user)
    ) -> UserDTO:
        if roles and current_user.role not in roles:
            raise HTTPException(
                status_code = status.HTTP_403_FORBIDDEN,
                detail      = f'Role {current_user.role.value} is not allowed for this operation'
            )
        return current_user

    return role_checker
