from .api_core_dto import BaseResponseDTO

from pydantic import BaseModel, Field, ConfigDict, field_validator
from uuid import UUID
import re

HEX_COLOR_RE = re.compile(r'^[0-9A-Fa-f]{6}$')

class LabelCreateDTO(BaseModel):
    label_name:  str = Field(min_length=1, max_length=128)
    # Цвет класса: ровно 6 hex-символов 0-F, без `#`. Поле обязательное.
    label_color: str = Field(min_length=6, max_length=6)

    @field_validator('label_color')
    @classmethod
    def check_hex_color(cls, value: str) -> str:
        if not HEX_COLOR_RE.match(value):
            raise ValueError('label_color must be 6 hex characters in 0-F')
        return value.upper()

class LabelUpdateDTO(LabelCreateDTO):
    pass

class ProjectLabelDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id:          UUID
    project_id:  UUID
    label_name:  str
    label_index: int
    label_color: str

class LabelResponseDTO(BaseResponseDTO):
    label: ProjectLabelDTO | None = Field(default=None)

class LabelListResponseDTO(BaseResponseDTO):
    labels: list[ProjectLabelDTO] = Field(default_factory=list)
