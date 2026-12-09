from sqlalchemy import BigInteger, CheckConstraint, Column, DateTime, ForeignKey, Integer, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID

from .base_model import BaseModel


class TicketModel(BaseModel):
    __tablename__ = 'tickets'
    __table_args__ = (
        CheckConstraint("jsonb_typeof(form_data) = 'object'", name='ck_tickets_form_data_object'),
        CheckConstraint("jsonb_typeof(hesk_data) = 'object'", name='ck_tickets_hesk_data_object'),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    hesk_id = Column(BigInteger, unique=True)
    trackid = Column(Text, unique=True)
    form_id = Column(UUID(as_uuid=True), ForeignKey('forms.id', ondelete='SET NULL'), index=True)
    subject = Column(Text, nullable=False)
    message = Column(Text)
    message_html = Column(Text)
    u_name = Column(Text)
    u_email = Column(Text)
    category = Column(Integer)
    priority = Column(Integer)
    status = Column(Integer)
    form_data = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    hesk_data = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
