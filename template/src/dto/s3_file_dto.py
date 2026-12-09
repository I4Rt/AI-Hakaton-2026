"""Низкоуровневые DTO клиента VersityGW.

Предметные DTO файлов (владелец, тип, ответ API) сюда не добавляются —
для них отдельный файл в `dto`, а ответ API наследуется от `BaseResponseDTO`.
"""

from pydantic import BaseModel, Field
from datetime import datetime

class S3ObjectDTO(BaseModel):
    """Метаданные объекта в S3-хранилище (без тела файла)."""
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
