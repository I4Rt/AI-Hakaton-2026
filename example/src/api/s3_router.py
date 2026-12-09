from fastapi import APIRouter, Depends
from loguru import logger
from uuid import UUID

from .auth import get_current_user

from src.depends import get_data_service
from src.services.data_service import DataService
from src.dto.api_core_dto import BaseResponseDTO
from src.dto.user_dto import UserDTO
from src.dto.s3_file_dto import S3FileResponseDTO, S3FileListResponseDTO

# Личное хранилище пользователя (сквозное по всем датасетам).
# Здесь можно посмотреть все свои объекты и удалить файл ПОЛНОСТЬЮ.
# Загрузка изображения и его членство в датасете живут в image_router.
file_router = APIRouter(
    prefix='/user/s3',
    tags=['Хранилище файлов пользователя']
)

@file_router.get(
    '',
    response_model = S3FileListResponseDTO
)
def list_files(
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    """Все объекты хранилища текущего пользователя."""
    return S3FileListResponseDTO(
        route   = '/user/s3',
        success = True,
        files   = data_service.list_user_files(current_user)
    )

@file_router.get(
    '/{file_id}',
    response_model = S3FileResponseDTO
)
def get_file(
    file_id:      UUID,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    """Метаданные объекта. Доступны только владельцу файла."""
    return S3FileResponseDTO(
        route   = '/user/s3/{file_id}',
        success = True,
        file    = data_service.get_file(current_user, file_id)
    )

@file_router.delete(
    '/{file_id}',
    response_model = BaseResponseDTO
)
def delete_file(
    file_id:      UUID,
    current_user: UserDTO     = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service)
):
    """Полностью удаляет файл из хранилища.

    Каскадом исчезают все `Markup` этого файла во всех датасетах, затем удаляется
    объект в S3. В отличие от `DELETE .../image/{file_id}`, который лишь снимает
    файл с одного датасета.
    """
    data_service.delete_file_entirely(current_user, file_id)
    logger.info(f'File {file_id} fully deleted from storage')
    return BaseResponseDTO(
        route   = '/user/s3/{file_id}',
        success = True,
        context = f'File {file_id} deleted from storage'
    )
