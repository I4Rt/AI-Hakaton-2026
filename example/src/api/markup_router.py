from fastapi import APIRouter, Depends
from uuid import UUID

from .auth import get_current_user

from src.depends import get_data_service
from src.services.data_service import DataService
from src.dto.user_dto import UserDTO
from src.dto.markup_dto import CocoMarkupDTO, CocoMarkupDTOItem, CocoMarkupResponseDTO

# Разметка одного изображения в формате COCO — под-ресурс изображения.
# У изображения в датасете ровно одна разметка, поэтому это синглтон без своего
# идентификатора: адресуется через file_id родительского роутера.
# Тег не задаётся — наследуется от project_router (без задвоения в документации).
coco_markup_router = APIRouter(
    prefix='/coco'
)

@coco_markup_router.get(
    '',
    response_model = CocoMarkupResponseDTO
)
def get_markup(
    project_id:   UUID,
    dataset_id:   UUID,
    file_id:      UUID,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    """Разметка изображения в датасете."""
    markup = data_service.get_image_markup(current_user, project_id, dataset_id, file_id)
    return CocoMarkupResponseDTO(
        route   = '/project/{project_id}/dataset/{dataset_id}/image/{file_id}/coco',
        success = True,
        markup  = CocoMarkupDTOItem.model_validate(
            markup.model_dump(exclude={'markup_type', 's3_link'})
        )
    )

@coco_markup_router.put(
    '',
    response_model = CocoMarkupResponseDTO
)
def update_markup(
    project_id:   UUID,
    dataset_id:   UUID,
    file_id:      UUID,
    markup_dto:   CocoMarkupDTO,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    """Полностью заменяет разметку изображения.

    `category_id` каждой аннотации сверяется с `label_index` классов проекта,
    а состав полей — с типом задачи проекта (bbox для DET, segmentation для SEG).
    """
    markup = data_service.update_image_markup(
        current_user, project_id, dataset_id, file_id, markup_dto
    )
    return CocoMarkupResponseDTO(
        route   = '/project/{project_id}/dataset/{dataset_id}/image/{file_id}/coco',
        success = True,
        markup  = CocoMarkupDTOItem.model_validate(
            markup.model_dump(exclude={'markup_type', 's3_link'})
        )
    )
