from sqlalchemy import BigInteger, CheckConstraint, Column, DateTime, ForeignKey, Text, func
from sqlalchemy.dialects.postgresql import UUID

from .base_model import BaseModel


class TicketAttachmentModel(BaseModel):
    __tablename__ = 'ticket_attachments'
    __table_args__ = (
        CheckConstraint('size_bytes >= 0', name='ck_ticket_attachments_size_bytes'),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    ticket_id = Column(UUID(as_uuid=True), ForeignKey('tickets.id', ondelete='CASCADE'), nullable=False, index=True)
    bucket = Column(Text, nullable=False)
    object_key = Column(Text, nullable=False)
    file_name = Column(Text, nullable=False)
    content_type = Column(Text, nullable=False)
    size_bytes = Column(BigInteger, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
