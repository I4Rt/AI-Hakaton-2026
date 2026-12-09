from .api_core_dto import BaseResponseDTO
from src.tools.user_role import UserRole
from src.tools.security import MAX_PASSWORD_BYTES

from src.tools.mail_status import MailCodeStatus, MailStatus

from pydantic import BaseModel, Field, ConfigDict
from datetime import datetime
from uuid import UUID

class UserCreateDTO(BaseModel):
    """Тело запроса регистрации.

    Почта на первом этапе на актуальность не проверяется — только длина.
    Роль при публичной регистрации не принимается: всегда CONSUMER.
    """
    auth_code: str
    login:     str = Field(min_length=3, max_length=64)
    mail:      str = Field(min_length=3, max_length=255)
    password:  str = Field(min_length=8, max_length=MAX_PASSWORD_BYTES)
    user_name: str | None = Field(default=None, max_length=128)

class UserUpdateDTO(BaseModel):
    """
    TODO: Добавитьь описание
    """
    user_name: str | None = Field(default=None, max_length=128)


class UserDTO(BaseModel):
    """Публичное представление пользователя (без password_hash)."""
    model_config = ConfigDict(from_attributes=True)

    id:           UUID
    login:        str
    mail:         str
    user_name:    str | None
    role:         UserRole
    active:       bool
    # Публичная ссылка на аватар в S3 (ключ объекта наружу не отдаётся).
    s3_logo_link: str | None = Field(default=None)
    created_at:   datetime

class UserCredentialsDTO(UserDTO):
    """Внутреннее представление с хэшем пароля.

    Используется только слоем сервиса для проверки пароля и наружу не отдаётся.
    """
    password_hash: str

class UserResponseDTO(BaseResponseDTO):
    user: UserDTO | None = Field(default=None)
    auth_status: MailCodeStatus | None = Field(default=None)

class UserListResponseDTO(BaseResponseDTO):
    users: list[UserDTO] = Field(default_factory=list)

class IncreaseBalanceDTO(BaseModel):
    """Тело mock-эндпоинта пополнения баланса токенов."""
    amount: int = Field(gt=0)

class BalanceResponseDTO(BaseResponseDTO):
    user_id: UUID | None = Field(default=None)
    balance: int | None  = Field(default=None)

class WsTicketResponseDTO(BaseResponseDTO):
    """Одноразовый ticket для handshake WebSocket `/user/status`."""
    ticket:     str | None = Field(default=None)
    expires_in: int | None = Field(default=None, description='Секунды до истечения ticket')


class CutPasswordChangeDTO(BaseModel):
    new_password: str = Field(min_length=8, max_length=MAX_PASSWORD_BYTES)
    accept_code:  str

class PasswordChangeDTO(BaseModel):
    user_id:      UUID
    new_password: str = Field(min_length=8, max_length=MAX_PASSWORD_BYTES)
    accept_code:  str

class PasswordChangeStatusDTO(BaseModel):
    change_success: bool
    code_status:    MailCodeStatus
    context:        str | None     = Field(default=None)

class UserPasswordResetResponceDTO(BaseResponseDTO):
    password_change_status: PasswordChangeStatusDTO


class UserPublicDTO(BaseModel):
    user_id: UUID
    user_name: str
    s3_logo_link: str | None = Field(default=None)


class UserPublicResponceDTO(BaseResponseDTO):
    user_public: UserPublicDTO | None
    