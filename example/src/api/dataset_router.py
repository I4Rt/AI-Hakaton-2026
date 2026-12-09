from fastapi import APIRouter, Depends, Query, status
from loguru import logger
from uuid import UUID

from .image_router import image_router
from .auth import get_current_user

from src.depends import get_data_service
from src.services.data_service import DataService
from src.dto.api_core_dto import BaseResponseDTO
from src.dto.user_dto import UserDTO
from src.dto.dataset_dto import (
    DatasetCreateDTO,
    DatasetRenameDTO,
    DatasetResponseDTO,
    DatasetListResponseDTO
)

dataset_router = APIRouter(
    prefix='/dataset',
)

@dataset_router.post(
    '',
    response_model = DatasetResponseDTO,
    status_code    = status.HTTP_201_CREATED
)
def create_dataset(
    project_id:   UUID,
    dataset_dto:  DatasetCreateDTO,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    dataset = data_service.create_dataset(current_user, project_id, dataset_dto)
    logger.info(f'Dataset created: {dataset.id} in project {project_id}')
    return DatasetResponseDTO(
        route   = '/project/{project_id}/dataset',
        success = True,
        dataset = dataset
    )

@dataset_router.get(
    '',
    response_model = DatasetListResponseDTO
)
def list_datasets(
    project_id:   UUID,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    return DatasetListResponseDTO(
        route    = '/project/{project_id}/dataset',
        success  = True,
        datasets = data_service.list_datasets(current_user, project_id)
    )

@dataset_router.get(
    '/{dataset_id}',
    response_model = DatasetResponseDTO
)
def get_dataset(
    project_id:   UUID,
    dataset_id:   UUID,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    return DatasetResponseDTO(
        route   = '/project/{project_id}/dataset/{dataset_id}',
        success = True,
        dataset = data_service.get_dataset(current_user, project_id, dataset_id)
    )

@dataset_router.patch(
    '/{dataset_id}',
    response_model = DatasetResponseDTO
)
def rename_dataset(
    project_id:   UUID,
    dataset_id:   UUID,
    dataset_dto:  DatasetRenameDTO,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    dataset = data_service.rename_dataset(
        current_user, project_id, dataset_id, dataset_dto.dataset_name
    )
    return DatasetResponseDTO(
        route   = '/project/{project_id}/dataset/{dataset_id}',
        success = True,
        dataset = dataset
    )

@dataset_router.delete(
    '/{dataset_id}',
    response_model = BaseResponseDTO
)
def delete_dataset(
    project_id:   UUID,
    dataset_id:   UUID,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    """Удаляет датасет вместе с его разметкой (каскадом)."""
    data_service.delete_dataset(current_user, project_id, dataset_id)
    logger.info(f'Dataset deleted: {dataset_id}')
    return BaseResponseDTO(
        route   = '/project/{project_id}/dataset/{dataset_id}',
        success = True,
        context = f'Dataset {dataset_id} deleted'
    )

dataset_router.include_router(image_router, prefix='/{dataset_id}')
