from .api_core_dto import BaseResponseDTO
from src.tools.content_type import ContentType
from src.tools.markup_type import MarkupType

from pydantic import BaseModel, Field, ConfigDict
from datetime import datetime
from uuid import UUID

class S3FileDTO(BaseModel):
    """Объект хранилища. `s3_key`, бакет и POSIX-путь наружу не отдаются — это внутренние адреса."""
    model_config = ConfigDict(from_attributes=True)

    id:           UUID
    user_id:      UUID
    s3_link:      str
    content_type: ContentType
    created_at:   datetime

class S3ObjectRefDTO(BaseModel):
    """Координаты объекта (или группы объектов) для удаления из хранилища.

    `bucket = None` — бакет по типу контента: изображения и аватары — бакет
    по умолчанию, модели — бакет моделей.
    `is_prefix`     — `key` задаёт префикс: удаляются все объекты под ним
                      (например, прогон модели `{model_id}/`).
    """
    bucket:       str | None  = Field(default=None)
    key:          str
    content_type: ContentType = Field(default=ContentType.IMAGE)
    is_prefix:    bool        = Field(default=False)

class FileUploadResultDTO(BaseModel):
    """Результат загрузки: созданный объект и пустая разметка в датасете."""
    file:      S3FileDTO
    markup_id: UUID
    markup_type: MarkupType

class FileUploadResponseDTO(BaseResponseDTO):
    result: FileUploadResultDTO | None = Field(default=None)

class S3FileResponseDTO(BaseResponseDTO):
    file: S3FileDTO | None = Field(default=None)

class S3FileListResponseDTO(BaseResponseDTO):
    files: list[S3FileDTO] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Низкоуровневые DTO клиента VersityGW                                         #
# --------------------------------------------------------------------------- #

class S3ObjectDTO(BaseModel):
    """Метаданные объекта в S3-хранилище (без тела файла).

    `bucket` / `key`  — координаты объекта в S3.
    `size`            — размер тела в байтах.
    `etag`            — ETag объекта (обычно MD5 тела).
    `content_type`    — MIME-тип, если известен.
    `last_modified`   — время последней модификации по данным хранилища.
    `posix_path`      — абсолютный путь к файлу на диске (POSIX-бэкенд VersityGW).
    """
    bucket:        str
    key:           str
    size:          int | None      = Field(default=None, ge=0)
    etag:          str | None      = Field(default=None)
    content_type:  str | None      = Field(default=None)
    last_modified: datetime | None = Field(default=None)
    posix_path:    str

class S3FileLinksDTO(BaseModel):
    """Пара ссылок на один и тот же объект: локальная (POSIX) и удалённая (HTTPS)."""
    bucket:     str
    key:        str
    posix_path: str
    https_url:  str


class S3FileListDTO(BaseModel):
    id_list:     list[UUID] = Field(default=[])

class S3DeleteStatusDTO(BaseModel):
    obj_id:      UUID
    success:     bool
    context:     str | None = Field(default=None)

class S3DeleteStatusListDTO(BaseModel):
    status_list: list[S3DeleteStatusDTO] = Field(default=[])
