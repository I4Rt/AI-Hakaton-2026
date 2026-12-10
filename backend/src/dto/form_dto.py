from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .api_core_dto import BaseResponseDTO


class FormCreateDTO(BaseModel):
    name: str
    requirements: str = ''
    descriptions: str = ''


class FormDTO(FormCreateDTO):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    created_at: datetime
    updated_at: datetime


class FormFieldInputDTO(BaseModel):
    model_config = ConfigDict(extra='forbid')

    title: str
    requirements: str
    position: int = Field(ge=0, le=2**31 - 1)


class FormFieldCreateDTO(FormFieldInputDTO):
    form_id: UUID


class FormFieldDTO(FormFieldCreateDTO):
    model_config = ConfigDict(from_attributes=True)

    id: UUID


class FormFieldUpdateDTO(FormFieldInputDTO):
    id: UUID | None = None


class FormWithFieldsCreateDTO(FormCreateDTO):
    model_config = ConfigDict(extra='forbid')

    fields: list[FormFieldInputDTO] = Field(default_factory=list)


class FormUpdateDTO(BaseModel):
    model_config = ConfigDict(extra='forbid')

    name: str | None = None
    requirements: str | None = None
    descriptions: str | None = None
    fields: list[FormFieldUpdateDTO] | None = None

    @field_validator('name', 'requirements', 'descriptions', 'fields')
    @classmethod
    def reject_null(cls, value):
        if value is None:
            raise ValueError('Field cannot be null')
        return value

    @field_validator('fields')
    @classmethod
    def unique_field_ids(cls, fields: list[FormFieldUpdateDTO]) -> list[FormFieldUpdateDTO]:
        ids = [field.id for field in fields if field.id is not None]
        if len(set(ids)) != len(ids):
            raise ValueError('Duplicate form field IDs')
        return fields


class FormWithFieldsDTO(FormDTO):
    fields: list[FormFieldDTO]


class FormResponseDTO(BaseResponseDTO):
    form: FormWithFieldsDTO


class FormListResponseDTO(BaseResponseDTO):
    forms: list[FormWithFieldsDTO]
