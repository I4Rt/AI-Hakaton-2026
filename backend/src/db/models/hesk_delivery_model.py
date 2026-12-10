from sqlalchemy import Column, DateTime, ForeignKey, func
from sqlalchemy.dialects.postgresql import JSONB, UUID

from .base_model import BaseModel


class HeskDeliveryModel(BaseModel):
    __tablename__ = 'hesk_deliveries'

    ticket_id = Column(UUID(as_uuid=True), ForeignKey('tickets.id', ondelete='CASCADE'), primary_key=True)
    payload = Column(JSONB, nullable=False)
    next_attempt_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), index=True)
