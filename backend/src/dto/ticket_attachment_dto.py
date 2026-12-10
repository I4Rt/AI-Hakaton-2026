from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class TicketAttachmentCreateDTO(BaseModel):
    ticket_id: UUID
    bucket: str
    object_key: str
    file_name: str
    content_type: str
    size_bytes: int = Field(ge=0, le=2**63 - 1)


class TicketAttachmentDTO(TicketAttachmentCreateDTO):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    created_at: datetime
