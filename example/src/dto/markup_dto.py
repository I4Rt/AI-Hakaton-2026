"""DTO разметки в фиксированной схеме COCO (пофайловое представление).

Хранится пообъектно: в `labels_json` лежат аннотации одного изображения.
Полный COCO-датасет (`images` / `annotations` / `categories`) собирается при
экспорте: `categories` берутся из `ProjectLabel`, `images` — из `S3FileModel`.
"""

from .api_core_dto import BaseResponseDTO
from src.tools.markup_type import MarkupType

from pydantic import BaseModel, Field, ConfigDict, field_validator
from datetime import datetime
from uuid import UUID

class CocoAnnotationDTO(BaseModel):
    """Одна аннотация COCO. `category_id` ссылается на ProjectLabel.label_index."""
    model_config = ConfigDict(extra='forbid')

    category_id:  int = Field(ge=0)
    # detection: [x, y, width, height]
    bbox:         list[float] | None = Field(default=None)
    # segmentation: список полигонов, каждый — [x1, y1, x2, y2, ...]
    segmentation: list[list[float]] | None = Field(default=None)
    area:         float | None = Field(default=None, ge=0)
    iscrowd:      int = Field(default=0, ge=0, le=1)

    @field_validator('bbox')
    @classmethod
    def check_bbox(cls, value: list[float] | None) -> list[float] | None:
        if value is None:
            return value
        if len(value) != 4:
            raise ValueError('bbox must contain exactly 4 values: [x, y, width, height]')
        if value[2] <= 0 or value[3] <= 0:
            raise ValueError('bbox width and height must be positive')
        return value

    @field_validator('segmentation')
    @classmethod
    def check_segmentation(cls, value: list[list[float]] | None) -> list[list[float]] | None:
        if value is None:
            return value
        for polygon in value:
            if len(polygon) < 6 or len(polygon) % 2 != 0:
                raise ValueError(
                    'each segmentation polygon needs an even number of values and at least 3 points'
                )
        return value

class CocoMarkupDTO(BaseModel):
    """Разметка одного изображения."""
    model_config = ConfigDict(extra='forbid')

    annotations: list[CocoAnnotationDTO] = Field(default_factory=list)

class MarkupTypeUpdateDTO(BaseModel):
    """Смена типа использования изображения в обучении."""
    model_config = ConfigDict(extra='forbid')

    markup_type: MarkupType

class MarkupContentDTO(BaseModel):
    """Разметка изображения без метаданных train/val/test."""
    model_config = ConfigDict(from_attributes=True)

    id:          UUID
    s3_file_id:  UUID
    dataset_id:  UUID
    labels_json: CocoMarkupDTO
    created_at:  datetime
    updated_at:  datetime
    s3_link:     str

class CocoMarkupDTOItem(BaseModel):
    """Разметка для COCO-роутера без ссылок на хранилище."""
    model_config = ConfigDict(from_attributes=True)

    id:          UUID
    s3_file_id:  UUID
    dataset_id:  UUID
    labels_json: CocoMarkupDTO
    created_at:  datetime
    updated_at:  datetime

class MarkupDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id:          UUID
    s3_file_id:  UUID
    dataset_id:  UUID
    labels_json: CocoMarkupDTO
    markup_type: MarkupType
    created_at:  datetime
    updated_at:  datetime

class MarkupItemDTO(MarkupDTO):
    """Разметка вместе со ссылкой на изображение (для выдачи списка датасета)."""
    s3_link: str

class MarkupResponseDTO(BaseResponseDTO):
    markup: MarkupItemDTO | None = Field(default=None)

class MarkupContentResponseDTO(BaseResponseDTO):
    markup: MarkupContentDTO | None = Field(default=None)

class CocoMarkupResponseDTO(BaseResponseDTO):
    markup: CocoMarkupDTOItem | None = Field(default=None)

class MarkupListResponseDTO(BaseResponseDTO):
    markups: list[MarkupItemDTO] = Field(default_factory=list)
