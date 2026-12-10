from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

from .api_core_dto import BaseResponseDTO


class TicketSubmissionDTO(BaseModel):
    model_config = ConfigDict(extra='forbid')

    form_id: UUID | None = None
    subject: str
    message: str | None = None
    message_html: str | None = None
    u_name: str | None = None
    u_email: str | None = None
    form_data: dict[str, JsonValue] = Field(default_factory=dict)


class TicketFieldsDTO(TicketSubmissionDTO):
    model_config = ConfigDict(extra='ignore')

    hesk_id: int | None = None
    trackid: str | None = None
    hesk_data: dict[str, JsonValue] = Field(default_factory=dict)


class TicketSubmissionCreateDTO(TicketSubmissionDTO):
    category: int | None = None
    priority: int | None = None
    status: int | None = None


class TicketCreateDTO(TicketFieldsDTO):
    category: int | None = None
    priority: int | None = None
    status: int | None = None


class TicketDTO(TicketCreateDTO):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    created_at: datetime
    updated_at: datetime


class TicketListItemDTO(TicketFieldsDTO):
    id: UUID
    created_at: datetime
    updated_at: datetime
    category: str | None
    priority: str | None
    status: str | None


class TicketOptionDTO(BaseModel):
    id: int
    name: str


class TicketUpdateDTO(BaseModel):
    model_config = ConfigDict(extra='forbid')

    form_id: UUID | None = None
    subject: str | None = None
    message: str | None = None
    message_html: str | None = None
    u_name: str | None = None
    u_email: str | None = None
    category: int | None = None
    priority: int | None = None
    status: int | None = Field(default=None, description='3 — выполнен')
    form_data: dict[str, JsonValue] | None = None

    @field_validator('subject', 'form_data')
    @classmethod
    def reject_null(cls, value):
        if value is None:
            raise ValueError('Field cannot be null')
        return value


class TicketResponseDTO(BaseResponseDTO):
    ticket: TicketDTO


class TicketListResponseDTO(BaseResponseDTO):
    tickets: list[TicketListItemDTO]


class TicketStatusesResponseDTO(BaseResponseDTO):
    statuses: list[TicketOptionDTO]


class TicketPrioritiesResponseDTO(BaseResponseDTO):
    priorities: list[TicketOptionDTO]


class TicketCategoriesResponseDTO(BaseResponseDTO):
    categories: list[TicketOptionDTO]
