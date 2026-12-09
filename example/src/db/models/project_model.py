from .base_model import BaseModel
from src.tools.ml_task import MLTask

from sqlalchemy import Column, String, DateTime, ForeignKey, UniqueConstraint, func
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID
import uuid

class ProjectModel(BaseModel):

    __tablename__  = 'project_model'

    id             = Column(UUID(as_uuid=True), primary_key = True, default = uuid.uuid4)

    user_id        = Column(
        UUID(as_uuid=True),
        ForeignKey('user_model.id', ondelete='CASCADE'),
        nullable = False,
        index    = True
    )

    project_name   = Column(String(128), nullable = False)

    # Тип задачи проекта неизменяем после создания (контролируется на уровне сервиса).
    project_type   = Column(
        SAEnum(MLTask, name='ml_task', values_callable=lambda e: [i.value for i in e]),
        nullable = False
    )

    created_at     = Column(DateTime(timezone=True), nullable = False, server_default = func.now())

    __table_args__ = (
        UniqueConstraint('user_id', 'project_name', name='uq_project_user_name'),
    )
