from .api_core_dto import BaseResponseDTO

from pydantic import BaseModel, Field, ConfigDict
from datetime import datetime
from uuid import UUID

class DatasetCreateDTO(BaseModel):
    dataset_name: str = Field(min_length=1, max_length=128)

class DatasetRenameDTO(BaseModel):
    dataset_name: str = Field(min_length=1, max_length=128)

class DatasetDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id:             UUID
    project_id:     UUID
    dataset_name:   str
    created_at:     datetime
    last_edit_time: datetime

class DatasetResponseDTO(BaseResponseDTO):
    dataset: DatasetDTO | None = Field(default=None)

class DatasetListResponseDTO(BaseResponseDTO):
    datasets: list[DatasetDTO] = Field(default_factory=list)

class DatasetFileDeleteRequestDTO(BaseModel):
    id: UUID
    permanent: bool = Field(default=False)

class DatasetFileListDeleteRequestDTO(BaseModel):
    dataset_id: UUID
    file_list: list[DatasetFileDeleteRequestDTO] 

class DatasetFileDeleteStatusDTO(BaseModel):
    obj_id:  UUID
    success: bool
    context: str|None = Field(default=None)

class DatasetFileDeleteStatusListDTO(BaseModel):
    dataset_id: UUID
    status_list: list
