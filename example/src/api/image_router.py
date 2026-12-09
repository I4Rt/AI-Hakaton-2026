from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from loguru import logger
from uuid import UUID

from .markup_router import coco_markup_router
from .auth import get_current_user

from src.depends import get_data_service
from src.services.data_service import DataService
from src.dto.api_core_dto import BaseResponseDTO
from src.dto.user_dto import UserDTO
from src.dto.s3_file_dto import FileUploadResponseDTO
from src.dto.markup_dto import (
    MarkupContentDTO,
    MarkupContentResponseDTO,
    MarkupListResponseDTO,
    MarkupResponseDTO,
    MarkupTypeUpdateDTO
)
from src.tools.markup_type import MarkupType

# Изображения датасета: добавление/список/исключение из датасета.
# Разметка каждого изображения вынесена в подроутер coco.
# Тег не задаётся намеренно — он наследуется от родительского project_router,
# иначе операции задвоились бы в нескольких группах документации.
image_router = APIRouter(
    prefix='/image'
)

@image_router.post(
    '',
    response_model = FileUploadResponseDTO,
    status_code    = status.HTTP_201_CREATED
)
async def upload_image(
    project_id:   UUID,
    dataset_id:   UUID,
    file:         UploadFile  = File(...),
    markup_type:  MarkupType  = Form(default=MarkupType.TRAIN),
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    """Загружает изображение в датасет одной логической операцией.

    S3 → запись `S3FileModel` → пустая разметка `Markup`. Наличие разметки и
    определяет присутствие файла в датасете.
    """
    payload = await file.read()

    result = data_service.upload_image_to_dataset(
        current_user = current_user,
        project_id   = project_id,
        dataset_id   = dataset_id,
        filename     = file.filename,
        data         = payload,
        mime_type    = file.content_type,
        markup_type  = markup_type
    )

    logger.info(f'Uploaded {file.filename} into dataset {dataset_id}')
    return FileUploadResponseDTO(
        route   = '/project/{project_id}/dataset/{dataset_id}/image',
        success = True,
        result  = result
    )

@image_router.get(
    '',
    response_model = MarkupListResponseDTO
)
async def list_images(
    project_id:   UUID,
    dataset_id:   UUID,
    limit:        int | None = None,
    offset:       int = 0,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    """Состав датасета: по записи на каждое изображение вместе с его разметкой."""
    return MarkupListResponseDTO(
        route   = '/project/{project_id}/dataset/{dataset_id}/image',
        success = True,
        markups = data_service.list_dataset_images(current_user, project_id, dataset_id, limit, offset)
    )

@image_router.get(
    '/{image_id}',
    response_model = MarkupContentResponseDTO
)
async def get_image(
    project_id:   UUID,
    dataset_id:   UUID,
    image_id:     UUID,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    """Одна запись изображения в датасете (без типа train/val/test)."""
    markup = data_service.get_image_markup(current_user, project_id, dataset_id, image_id)
    return MarkupContentResponseDTO(
        route   = '/project/{project_id}/dataset/{dataset_id}/image/{image_id}',
        success = True,
        markup  = MarkupContentDTO.model_validate(markup.model_dump(exclude={'markup_type'}))
    )

@image_router.delete(
    '/{file_id}',
    response_model = BaseResponseDTO
)
async def remove_image(
    project_id:   UUID,
    dataset_id:   UUID,
    file_id:      UUID,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    """Исключает изображение из датасета.

    Если на файл ссылается только этот датасет — удаляется и сам объект S3,
    иначе снимается лишь принадлежность к датасету (правила 6.3). Полное
    удаление файла из хранилища — через `DELETE /user/s3/{file_id}`.
    """
    data_service.remove_image_from_dataset(current_user, project_id, dataset_id, file_id)
    logger.info(f'Image {file_id} removed from dataset {dataset_id}')
    return BaseResponseDTO(
        route   = '/project/{project_id}/dataset/{dataset_id}/image/{file_id}',
        success = True,
        context = f'Image {file_id} removed from dataset {dataset_id}'
    )

@image_router.patch(
    '/{file_id}',
    response_model = MarkupResponseDTO
)
async def update_image_markup_type(
    project_id:   UUID,
    dataset_id:   UUID,
    file_id:      UUID,
    markup_dto:   MarkupTypeUpdateDTO,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    """Меняет тип использования изображения в обучении (TRN/VAL/TST)."""
    markup = data_service.update_image_markup_type(
        current_user = current_user,
        project_id   = project_id,
        dataset_id   = dataset_id,
        file_id      = file_id,
        markup_type  = markup_dto.markup_type
    )
    return MarkupResponseDTO(
        route   = '/project/{project_id}/dataset/{dataset_id}/image/{file_id}',
        success = True,
        markup  = markup
    )

image_router.include_router(coco_markup_router, prefix='/{file_id}')
