from .api_core_dto import BaseResponseDTO
from src.tools.ml_task import MLTask

from pydantic import BaseModel, Field, ConfigDict
from datetime import datetime
from uuid import UUID

class ProjectCreateDTO(BaseModel):
    """Тип задачи задаётся при создании и в дальнейшем неизменяем."""
    project_name: str    = Field(min_length=1, max_length=128)
    project_type: MLTask

class ProjectRenameDTO(BaseModel):
    """Переименование. `project_type` намеренно не принимается."""
    project_name: str = Field(min_length=1, max_length=128)

class ProjectDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id:           UUID
    user_id:      UUID
    project_name: str
    project_type: MLTask
    created_at:   datetime

class ProjectResponseDTO(BaseResponseDTO):
    project: ProjectDTO | None = Field(default=None)

class ProjectListResponseDTO(BaseResponseDTO):
    projects: list[ProjectDTO] = Field(default_factory=list)
