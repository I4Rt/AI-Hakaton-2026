from .base_model import BaseModel
from src.tools.user_role import UserRole

from sqlalchemy import Column, String, Boolean, Integer, DateTime, CheckConstraint, func
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID
import uuid

class UserModel(BaseModel):

    __tablename__  = 'user_model'

    id             = Column(UUID(as_uuid=True), primary_key = True,  default = uuid.uuid4             )

    login          = Column(String(64),         nullable    = False, unique  = True, index = True     )
    mail           = Column(String(255),        nullable    = False, unique  = True, index = True     )
    user_name      = Column(String(128),        nullable    = True                                    )
    password_hash  = Column(String(255),        nullable    = False                                   )

    # Аватар пользователя в S3: публичная ссылка (для отдачи наружу) и ключ
    # объекта (для управления объектом внутри приложения — перезапись/удаление).
    s3_logo_link   = Column(String(1024),       nullable = True                                       )
    s3_logo_key    = Column(String(1024),       nullable = True                                       )

    role           = Column(
        SAEnum(UserRole, name='user_role', values_callable=lambda e: [i.value for i in e]),
        nullable      = False,
        default       = UserRole.CONSUMER,
        server_default= UserRole.CONSUMER.value
    )

    active         = Column(Boolean,            nullable    = False, default = True, server_default = 'true')

    # Баланс токенов на обучение. Стоимость обучения списывается целиком при запуске
    # и возвращается при FAILED, пополняется через mock-эндпоинт. Дефолт при регистрации — 1000.
    available_tokens = Column(Integer,          nullable    = False, default = 1000, server_default = '1000')

    created_at     = Column(DateTime(timezone=True), nullable = False, server_default = func.now()     )

    __table_args__ = (
        CheckConstraint('char_length(login) >= 3', name='ck_user_login_min_len'),
        CheckConstraint('available_tokens >= 0',   name='ck_user_tokens_non_negative'),
    )

    # Актуальность почты на первом этапе не проверяется (валидация формата — второй этап).
    # second step will be added Payments data
