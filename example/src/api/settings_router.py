"""Служебный API управления обучением (обратная связь для сервиса обучения).

Вызовы «сервис→сервис»: сервис обучения перед каждым следующим этапом
спрашивает шлюз, нужно ли остановить прогон. `last_stage` принимается
для совместимости и на решение не влияет. Токены за этапы не
списываются — обучение оплачивается целиком при запуске.

TODO: закрыть служебной авторизацией (сервис-токен) — сейчас открыто для отладки.
"""
from fastapi import APIRouter, Depends, Query
from loguru import logger
from uuid import UUID

from .auth import require_role
from src.tools.user_role import UserRole

from src.depends import get_data_service
from src.services.data_service import DataService
from src.dto.billing_dto import TrainingTokensBillingUpdateDTO, TrainingTokensResponceDTO
from src.dto.user_dto import UserDTO

settings_router = APIRouter(
    prefix='/settings',
    tags=['Управление настройками сервиса']
)

@settings_router.get(
    '/tokens'
)
def get_tokens(
    training_service: DataService = Depends(get_data_service)
) -> TrainingTokensResponceDTO:
    result = training_service.get_training_tokens_billing_multiplicator()
    return TrainingTokensResponceDTO(
        route='/settings/tokens',
        success=True,
        pricing=result
    )

@settings_router.patch(
    '/tokens'
)
def change_tokens(
    tokens_update: TrainingTokensBillingUpdateDTO,
    training_service: DataService = Depends(get_data_service),
    current_user: UserDTO  = Depends(require_role(UserRole.ADMINISTRATOR)),
) -> TrainingTokensResponceDTO:
    result = training_service.update_training_tokens_billing_multiplicator(
        tokens_update
    )
    return TrainingTokensResponceDTO(
        route='/settings/tokens',
        success=True,
        pricing=result
    )
