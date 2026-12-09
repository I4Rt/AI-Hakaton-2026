from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from loguru import logger
from uuid import UUID

from .auth import get_current_user, require_role

from src.depends import get_data_service
from src.services.data_service import DataService
from src.dto.api_core_dto import BaseResponseDTO
from src.dto.mail_dto import *
from src.dto.user_dto import UserCreateDTO, UserUpdateDTO, UserDTO, \
    UserResponseDTO, UserListResponseDTO, IncreaseBalanceDTO, \
    BalanceResponseDTO, WsTicketResponseDTO, UserPasswordResetResponceDTO, \
    PasswordChangeDTO, CutPasswordChangeDTO, UserPublicResponceDTO

from src.tools.user_role import UserRole
from src.tools.mail_status import MailCodeStatus, MailStatus
from .model_router import model_router

user_router = APIRouter(
    prefix='/user',
    tags=['Управление пользователями']
)

@user_router.post(
    '/public',
)
def get_public(
    mail:   str,
    data_service: DataService = Depends(get_data_service)
) -> UserPublicResponceDTO:
    try:
        user_public = data_service.get_user_public(
            mail
        )
        return UserPublicResponceDTO(route='/user/public', success=True, user_public=user_public)
    except Exception as e:
        logger.debug(f'Exception {type(e)}, {e}')
        return UserPublicResponceDTO(route='/user/public', success=False, user_public=None, context=str(e))


@user_router.post(
    '/mail',
)
def auth_mail(
    mail_dto:   MailDTO,
    data_service: DataService = Depends(get_data_service)
) -> MailCodeSetResponseDTO:
    try:
        mail_status = data_service.set_auth_code(
            mail_dto
        )
        logger.debug(f'mail_status {type(mail_status)}, {mail_status.model_dump_json()}')
        logger.debug(mail_status)
        return MailCodeSetResponseDTO(route='/user/mail', success=True, mail_status=mail_status)
    except Exception as e:
        logger.debug(f'Exception {type(e)}, {e}')
        return MailCodeSetResponseDTO(route='/user/mail', success=False, mail_status=None, context=str(e))

@user_router.post(
    '{user_id}/reset',
)
def reset_mail(
    user_id:      UUID,
    data_service: DataService = Depends(get_data_service)
) -> MailCodeSetResponseDTO:
    try:
        mail_status = data_service.set_pw_reset_code(
            user_id
        )
        return MailCodeSetResponseDTO(route='/user/{user_id}/reset', success=True, mail_status=mail_status)
    except data_service.AuthenticationException as e:
        return MailCodeSetResponseDTO(route='/user/{user_id}/reset', success=False, mail_status=None, context=f'User with id {user_id} do not exist')
    except Exception as e:
        return MailCodeSetResponseDTO(route='/user/{user_id}/reset', success=False, mail_status=None, context=str(e))


@user_router.post(
    '/{user_id}/password',
)
def reset_password(
    user_id: UUID,
    password_change_request: CutPasswordChangeDTO,
    data_service: DataService = Depends(get_data_service)
) -> UserPasswordResetResponceDTO:
    try:
        pw_change_status = data_service.change_user_password(
            PasswordChangeDTO(
                user_id=user_id,
                new_password=password_change_request.new_password,
                accept_code=password_change_request.accept_code
            )
        )
        return UserPasswordResetResponceDTO(
            route='/user/{user_id}/password',
            success=True,
            password_change_status=pw_change_status
        )
    except data_service.AuthenticationException as e:
        return UserPasswordResetResponceDTO(
            route='/user/{user_id}/password',
            success=False,
            context=f'User with id {user_id} do not exist'
        )

@user_router.post(
    '/register',
    status_code    = status.HTTP_201_CREATED
)
def register_user(
    user_dto:     UserCreateDTO,
    data_service: DataService = Depends(get_data_service)
) -> UserResponseDTO:
    """Публичная регистрация. Роль всегда CONSUMER."""
    auth_status = data_service.accept_auth_code(
        MailCodeDTO(
            mail=user_dto.mail,
            code=user_dto.auth_code
        )
    )
    try:
        if auth_status.status == MailCodeStatus.ACCEPTED:
            user = data_service.create_user(user_dto, role=UserRole.CONSUMER) # TODO: Add register status code
            logger.info(f'User registered: {user.login}')
            return UserResponseDTO(route='/user/register', success=True, auth_status=auth_status.status, user=user)
        return UserResponseDTO(route='/user/register', success=False, auth_status=auth_status.status, user=None)
    except Exception as e:
        return UserResponseDTO(route='/user/register', success=False, auth_status=auth_status.status, user=None, context=str(e))

@user_router.get(
    '/auth',
    response_model = UserResponseDTO
)
def authenticate_user(
    current_user: UserDTO = Depends(get_current_user)
):
    """Проверка учётных данных (HTTP Basic)."""
    return UserResponseDTO(
        route   = '/user/auth',
        success = True,
        context = 'Authenticated',
        user    = current_user
    )

@user_router.get(
    '/ws-ticket',
    response_model = WsTicketResponseDTO
)
def issue_ws_ticket(
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    """Одноразовый ticket для браузерного WebSocket `/user/status`.

    HTTP Basic, как у `/user/auth`. Ticket живёт `expires_in` секунд и
    сгорает при первом handshake (`?ticket=`). Повторное подключение —
    новый запрос сюда.
    """
    ticket, expires_in = data_service.issue_ws_ticket(current_user.id)
    return WsTicketResponseDTO(
        route      = '/user/ws-ticket',
        success    = True,
        ticket     = ticket,
        expires_in = expires_in
    )

@user_router.get(
    '/me',
    response_model = UserResponseDTO
)
def get_me(
    current_user: UserDTO = Depends(get_current_user)
):
    return UserResponseDTO(route='/user/me', success=True, user=current_user)

@user_router.get(
    '/{user_id}',
    response_model = UserResponseDTO
)
def get_user(
    user_id: UUID,
    data_service: DataService = Depends(get_data_service)
):
    current_user = data_service.get_user(
        user_id
    )
    return UserResponseDTO(
        route='/user/{user_id}', 
        success=True, 
        user=current_user
    )

@user_router.put(
    '/{user_id}',
    response_model = UserResponseDTO,
    status_code    = status.HTTP_201_CREATED
)
def update_user(
    user_id:         UUID,
    user_update_dto: UserUpdateDTO,
    data_service:    DataService = Depends(get_data_service),
    user:            UserDTO     = Depends(get_current_user) 
):
    if user.id == user_id or user.role == UserRole.ADMINISTRATOR:
        user = data_service.update_user_safe(user_id, user_update_dto)
        logger.info(f'User updated: {user_id}')
        return UserResponseDTO(route='/user/{user_id}', success=True, user=user)
    else:
        return UserResponseDTO(route='/user/{user_id}', success=False, user=user, contex=f"Insufficient permissions to edit user {user_id}")

@user_router.put(
    '/{user_id}/avatar',
    response_model = UserResponseDTO
)
async def update_avatar(
    user_id:      UUID,
    file:         UploadFile  = File(...),
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    """Смена аватара пользователя (владелец или администратор).

    Новое изображение загружается в S3, ссылка пишется в БД, и лишь после
    успешной записи из S3 удаляется прежний аватар.
    """
    payload = await file.read()

    user = data_service.set_user_avatar(
        current_user = current_user,
        user_id      = user_id,
        filename     = file.filename,
        data         = payload,
        mime_type    = file.content_type
    )

    logger.info(f'Avatar updated for user {user_id}')
    return UserResponseDTO(route='/user/{user_id}/avatar', success=True, user=user)

@user_router.get(
    '',
    response_model = UserListResponseDTO
)
def list_users(
    current_user: UserDTO  = Depends(require_role(UserRole.ADMINISTRATOR)),
    data_service: DataService = Depends(get_data_service)
):
    """Список пользователей — только для администратора."""
    return UserListResponseDTO(
        route   = '/user',
        success = True,
        users   = data_service.list_users()
    )

@user_router.delete(
    '/{user_id}',
    response_model = BaseResponseDTO
)
def delete_user(
    user_id:      UUID,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    """Удаление пользователя: администратор — любого, пользователь — только себя."""
    if current_user.role != UserRole.ADMINISTRATOR and current_user.id != user_id:
        raise HTTPException(
            status_code = status.HTTP_403_FORBIDDEN,
            detail      = 'Only the owner or an administrator can delete this user'
        )

    data_service.delete_user(user_id)

    logger.info(f'User deleted: {user_id}')
    return BaseResponseDTO(
        route   = '/user/{user_id}',
        success = True,
        context = f'User {user_id} deleted'
    )

@user_router.post(
    '/{user_id}/increaze_balance',
    response_model = BalanceResponseDTO
)
def increaze_balance(
    user_id:      UUID,
    body:         IncreaseBalanceDTO,
    data_service: DataService = Depends(get_data_service)
):
    """Mock-пополнение баланса токенов пользователя (для тестов биллинга).

    TODO: закрыть служебной авторизацией — сейчас открыт для простоты отладки.
    """
    balance = data_service.increase_balance(user_id, body.amount)
    return BalanceResponseDTO(
        route   = '/user/{user_id}/increaze_balance',
        success = True,
        context = f'Balance increased by {body.amount}',
        user_id = user_id,
        balance = balance
    )

user_router.include_router(
    model_router,
    prefix='/{user_id}/project/{project_id}/dataset/{dataset_id}',
)
