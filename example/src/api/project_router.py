from fastapi import APIRouter, Depends, Query, status
from loguru import logger
from uuid import UUID

from .dataset_router import dataset_router
from .label_router import label_router
from .auth import get_current_user

from src.depends import get_data_service
from src.services.data_service import DataService
from src.dto.api_core_dto import BaseResponseDTO
from src.dto.user_dto import UserDTO
from src.dto.project_dto import (
    ProjectCreateDTO,
    ProjectRenameDTO,
    ProjectResponseDTO,
    ProjectListResponseDTO
)

project_router = APIRouter(
    prefix='/project',
    # Единый тег на всё дерево проекта: классы, датасеты, изображения и разметка
    # включаются подроутерами без собственных тегов, чтобы операции не
    # задваивались в документации.
    tags=['Проекты: классы, датасеты, изображения и COCO-разметка']
)

@project_router.post(
    '',
    response_model = ProjectResponseDTO,
    status_code    = status.HTTP_201_CREATED
)
def create_project(
    project_dto:  ProjectCreateDTO,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    """Создаёт проект. Тип задачи (MLTask) задаётся здесь и далее неизменяем."""
    project = data_service.create_project(current_user, project_dto)
    logger.info(f'Project created: {project.id} ({project.project_type.value})')
    return ProjectResponseDTO(route='/project', success=True, project=project)

@project_router.get(
    '',
    response_model = ProjectListResponseDTO
)
def list_projects(
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    return ProjectListResponseDTO(
        route    = '/project',
        success  = True,
        projects = data_service.list_projects(current_user)
    )

@project_router.get(
    '/{project_id}',
    response_model = ProjectResponseDTO
)
def get_project(
    project_id:   UUID,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    return ProjectResponseDTO(
        route   = '/project/{project_id}',
        success = True,
        project = data_service.get_project(current_user, project_id)
    )

@project_router.patch(
    '/{project_id}',
    response_model = ProjectResponseDTO
)
def rename_project(
    project_id:   UUID,
    project_dto:  ProjectRenameDTO,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    """Переименование проекта. Сменить тип задачи нельзя."""
    project = data_service.rename_project(
        current_user, project_id, project_dto.project_name
    )
    return ProjectResponseDTO(
        route   = '/project/{project_id}',
        success = True,
        project = project
    )

@project_router.delete(
    '/{project_id}',
    response_model = BaseResponseDTO
)
def delete_project(
    project_id:   UUID,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    """Удаляет проект вместе с классами, датасетами и разметкой (каскадом)."""
    data_service.delete_project(current_user, project_id)
    logger.info(f'Project deleted: {project_id}')
    return BaseResponseDTO(
        route   = '/project/{project_id}',
        success = True,
        context = f'Project {project_id} deleted'
    )

project_router.include_router(label_router,   prefix='/{project_id}')
project_router.include_router(dataset_router, prefix='/{project_id}')
