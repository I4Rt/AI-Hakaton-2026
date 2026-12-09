from fastapi import APIRouter, Depends, status
from uuid import UUID

from .auth import get_current_user

from src.depends import get_data_service
from src.services.data_service import DataService
from src.dto.api_core_dto import BaseResponseDTO
from src.dto.user_dto import UserDTO
from src.dto.label_dto import LabelCreateDTO, LabelUpdateDTO, LabelResponseDTO, LabelListResponseDTO

label_router = APIRouter(
    prefix='/label',
)

@label_router.post(
    '',
    response_model = LabelResponseDTO,
    status_code    = status.HTTP_201_CREATED
)
def create_label(
    project_id:   UUID,
    label_dto:    LabelCreateDTO,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    """Создаёт класс проекта (не более 80). Индекс назначается автоматически."""
    label = data_service.create_label(current_user, project_id, label_dto)
    return LabelResponseDTO(route='/project/{project_id}/label', success=True, label=label)

@label_router.get(
    '',
    response_model = LabelListResponseDTO
)
def list_labels(
    project_id:   UUID,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    return LabelListResponseDTO(
        route   = '/project/{project_id}/label',
        success = True,
        labels  = data_service.list_labels(current_user, project_id)
    )

@label_router.put(
    '/{label_id}',
    response_model = LabelResponseDTO,
    status_code    = status.HTTP_200_OK
)
def update_label(
    project_id:   UUID,
    label_id:     UUID,
    label_dto:    LabelUpdateDTO,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    label = data_service.update_label(current_user, project_id, label_id, label_dto)
    return LabelResponseDTO(route='/project/{project_id}/label/{label_id}', success=True, label=label)

@label_router.delete(
    '/{label_id}',
    response_model = BaseResponseDTO
)
def delete_label(
    project_id:   UUID,
    label_id:     UUID,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    data_service.delete_label(current_user, project_id, label_id)
    return BaseResponseDTO(
        route   = '/project/{project_id}/label/{label_id}',
        success = True,
        context = f'Label {label_id} deleted'
    )
