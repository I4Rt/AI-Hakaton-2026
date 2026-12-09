from .api_core_dto import BaseResponseDTO
from src.tools.conversion_mode import ConversionPlatform, ConversionMode
from src.tools.conversion_mode_preset import ConversationModeInfo, ConversationPreset
from src.tools.model_type import ModelType

from pydantic import BaseModel, Field, ConfigDict
from datetime import datetime
from enum import Enum
from typing import Any
from uuid import UUID


class ConversionStartDTO(BaseModel):
    conversion_mode: ConversionMode
    conversion_platform: ConversionPlatform

class ConversationStartInfoDTO(BaseModel):
    quantized_model_id: UUID
    created_at:         datetime
    finished_at:        datetime | None = Field(default=None)

class ConversionModelDTO(BaseModel):
    id:       UUID

    user_id:               UUID
    model_id:              UUID

    model_type:            ModelType
    conversation_mode:     ConversionMode
    conversation_platform: ConversionPlatform

    created_at:            datetime 
    updated_at:            datetime | None  = Field(default=None)
    is_healthy:            bool             = Field(default=True)

    s3_file_id:            UUID     | None  = Field(default=None)
    s3_bucket:             str      | None  = Field(default=None)
    s3_key:                str      | None  = Field(default=None)
    s3_link:               str      | None  = Field(default=None)
    s3_posix:              str      | None  = Field(default=None)

class ConversationModelResponseDTO(BaseResponseDTO):
    model: ConversionModelDTO


class ConversationQueueTask(ConversionStartDTO):
    conversion_id: UUID
    model_id:      UUID
    model_path:    str
    model_type:    ModelType

class ConversionResultDTO(BaseModel):
    conversion_id:      UUID
    is_healthy:         bool 
    updated_at:         datetime
    
    s3_file_id:         UUID     | None  = Field(default=None)
    s3_bucket:          str      | None  = Field(default=None)
    s3_key:             str      | None  = Field(default=None)
    s3_link:            str      | None  = Field(default=None)
    s3_posix:           str      | None  = Field(default=None)

class ConversionResponceDTO(BaseResponseDTO):
    conversion: ConversionModelDTO | None

class ConversionListResponceDTO(BaseResponseDTO):
    conversion_list: list[ConversionModelDTO] | None

__all__ = [
    'ConversionStartDTO', 
    'ConversationStartInfoDTO', 
    'ConversionModelDTO', 
    'ConversationModelResponseDTO', 
    'ConversationQueueTask',
    'ConversionResponceDTO',
    'ConversionListResponceDTO'
]