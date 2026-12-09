"""API запуска и просмотра обученных моделей по датасету.

Пути (вложены в /user):
  POST /user/{user_id}/project/{project_id}/dataset/{dataset_id}/model
  POST /user/{user_id}/project/{project_id}/dataset/{dataset_id}/model/cost
  GET  /user/{user_id}/project/{project_id}/dataset/{dataset_id}/model
  GET  /user/{user_id}/project/{project_id}/dataset/{dataset_id}/model/train-presets
  GET  /user/{user_id}/project/{project_id}/dataset/{dataset_id}/model/{model_id}

Стоимость обучения списывается целиком при запуске (`/model/cost` — узнать её
заранее с теми же настройками) и возвращается, если обучение завершилось ошибкой.
Модель обновляется после каждого этапа обучения (метрики, статус, эпохи, веса).
POSIX-путь чекпоинта наружу не отдаётся — только presigned HTTPS-ссылка VersityGW.
`id` модели — это `task_id` обучения (остановка — `/service/training/tasks/{id}/stop`).
"""
from fastapi import APIRouter, Depends, status
from loguru import logger
from uuid import UUID

from .auth import get_current_user

from src.depends import get_training_service
from src.services.training_service import TrainingService
from src.dto.api_core_dto import BaseResponseDTO
from src.dto.user_dto import UserDTO
from src.dto.billing_dto import TokenBillingResponseDTO
from src.dto.training_dto import (
    TrainingStartDTO,
    TrainingRestartDTO,
    TrainingContinueDTO,
    TrainingStopDTO,
    TrainingModelResponseDTO,
    TrainingModelListResponseDTO,
    TrainPresetsResponseDTO
)

from src.tools.train_mode_preset import (
    list_train_modes,
    list_train_presets,
)

model_router = APIRouter(
    prefix='/model',
)

@model_router.post(
    '/create',
    response_model = TrainingModelResponseDTO,
    status_code    = status.HTTP_201_CREATED,
)
def start_training(
    user_id:          UUID,
    project_id:       UUID,
    dataset_id:       UUID,
    start_dto:        TrainingStartDTO,
    current_user:     UserDTO         = Depends(get_current_user),
    training_service: TrainingService = Depends(get_training_service),
):
    """Запускает обучение модели на выбранном датасете. Стоимость списывается сразу (402 — не хватает токенов)."""
    model = training_service.start_training(
        current_user, user_id, project_id, dataset_id, start_dto
    )
    logger.info(
        f'Training started: model={model.id} dataset={dataset_id} '
        f'type={model.model_type.value} train_mode={model.train_mode.value} epochs={model.epochs_target} '
        f'tokens_spent={model.tokens_spent}'
    )
    return TrainingModelResponseDTO(
        route   = '/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model/create',
        success = True,
        model   = model,
    )

@model_router.post(
    '{model_id}/restart',
)
def restart_training(
    model_id:             UUID,
    training_restart_dto: TrainingRestartDTO,
    current_user:         UserDTO         = Depends(get_current_user),
    training_service:     TrainingService = Depends(get_training_service),
):
    model = training_service.restart_training(
        model_id     = model_id,
        current_user = current_user, # extand outside?
        restart_dto  = training_restart_dto
    )

    return TrainingModelResponseDTO(
        route   = '/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model/{model_id}/restart',
        success = True,
        model   = model,
    )

@model_router.post(
    '{model_id}/continue',
)
def continue_training(
    model_id:              UUID,
    training_continue_dto: TrainingContinueDTO, 
    current_user:          UserDTO         = Depends(get_current_user),
    training_service:      TrainingService = Depends(get_training_service),
):
    model = training_service.continue_training(
        model_id     = model_id,
        current_user = current_user, # extand outside?
        continue_dto = training_continue_dto
    )

    return TrainingModelResponseDTO(
        route   = '/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model{model_id}/continue',
        success = True,
        model   = model,
    )

@model_router.post(
    '{model_id}/stop',
)
def stop_training(
    model_id:              UUID,
    training_stop_dto:     TrainingStopDTO, 
    current_user:          UserDTO         = Depends(get_current_user),
    training_service:      TrainingService = Depends(get_training_service),
):
    model = training_service.stop_training(
        model_id     = model_id,
        current_user = current_user,
        stop_dto     = training_stop_dto
    )

    return TrainingModelResponseDTO(
        route   = '/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model{model_id}/stop',
        success = True,
        model   = model,
    )


@model_router.post(
    '/cost',
    response_model = TokenBillingResponseDTO,
)
def get_training_cost(
    user_id:          UUID,
    project_id:       UUID,
    dataset_id:       UUID,
    start_dto:        TrainingStartDTO,
    current_user:     UserDTO         = Depends(get_current_user),
    training_service: TrainingService = Depends(get_training_service),
):
    """Стоимость обучения в токенах при выбранных настройках — тело как у запуска обучения, без списания."""
    billing = training_service.get_training_cost(
        current_user, user_id, project_id, dataset_id, start_dto
    )
    return TokenBillingResponseDTO(
        route   = '/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model/cost',
        success = True,
        billing = billing,
    )


@model_router.get(
    '',
    response_model = TrainingModelListResponseDTO,
)
def list_models(
    user_id:          UUID,
    project_id:       UUID,
    dataset_id:       UUID,
    current_user:     UserDTO         = Depends(get_current_user),
    training_service: TrainingService = Depends(get_training_service),
):
    """Список обучений/моделей по датасету (без POSIX-путей чекпоинтов)."""
    models = training_service.list_models(current_user, user_id, project_id, dataset_id)
    return TrainingModelListResponseDTO(
        route   = '/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model',
        success = True,
        models  = models,
    )


@model_router.get(
    '/train-presets',
    response_model = TrainPresetsResponseDTO,
)
def get_train_presets(
    user_id:      UUID,
    project_id:   UUID,
    dataset_id:   UUID,
    current_user: UserDTO = Depends(get_current_user),
):
    """Режимы обучения с описанием и базовые пресеты с рекомендованным числом эпох.

    Пресет — только подсказка: в запуске обучения `epochs` передаётся явно.
    """
    return TrainPresetsResponseDTO(
        route   = '/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model/train-presets',
        success = True,
        modes   = list_train_modes(),
        presets = list_train_presets(),
    )


@model_router.get(
    '/{model_id}',
    response_model = TrainingModelResponseDTO,
)
def get_model(
    user_id:          UUID,
    project_id:       UUID,
    dataset_id:       UUID,
    model_id:         UUID,
    current_user:     UserDTO         = Depends(get_current_user),
    training_service: TrainingService = Depends(get_training_service),
):
    """Информация по конкретной модели и результатам обучения (только S3-ссылка)."""
    model = training_service.get_model(
        current_user, user_id, project_id, dataset_id, model_id
    )
    return TrainingModelResponseDTO(
        route   = '/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model/{model_id}',
        success = True,
        model   = model,
    )


from .conversation_router import conversion_router

model_router.include_router(conversion_router, prefix='/{model_id}')
