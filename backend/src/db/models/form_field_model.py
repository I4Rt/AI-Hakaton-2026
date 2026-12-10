from sqlalchemy import CheckConstraint, Column, ForeignKey, Index, Integer, Text, func
from sqlalchemy.dialects.postgresql import UUID

from .base_model import BaseModel


class FormFieldModel(BaseModel):
    __tablename__ = 'form_fields'
    __table_args__ = (
        CheckConstraint('position >= 0', name='ck_form_fields_position'),
        Index('ix_form_fields_form_position', 'form_id', 'position', 'id'),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    form_id = Column(UUID(as_uuid=True), ForeignKey('forms.id', ondelete='CASCADE'), nullable=False)
    title = Column(Text, nullable=False)
    requirements = Column(Text, nullable=False)
    position = Column(Integer, nullable=False)
