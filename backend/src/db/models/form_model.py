from sqlalchemy import Column, DateTime, Text, func, text
from sqlalchemy.dialects.postgresql import UUID

from .base_model import BaseModel


class FormModel(BaseModel):
    __tablename__ = 'forms'

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    name = Column(Text, nullable=False)
    requirements = Column(Text, nullable=False, server_default=text("''"))
    descriptions = Column(Text, nullable=False, server_default=text("''"))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
