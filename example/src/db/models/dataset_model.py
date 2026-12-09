from .base_model import BaseModel

from sqlalchemy import Column, String, DateTime, ForeignKey, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
import uuid

class DatasetModel(BaseModel):

    __tablename__  = 'dataset_model'

    id             = Column(UUID(as_uuid=True), primary_key = True, default = uuid.uuid4)

    project_id     = Column(
        UUID(as_uuid=True),
        ForeignKey('project_model.id', ondelete='CASCADE'),
        nullable = False,
        index    = True
    )

    dataset_name   = Column(String(128), nullable = False)

    created_at     = Column(DateTime(timezone=True), nullable = False, server_default = func.now())
    # last edit time — позднее может быть перенесено в Redis (горячее состояние)
    last_edit_time = Column(
        DateTime(timezone=True),
        nullable       = False,
        server_default = func.now(),
        onupdate       = func.now()
    )

    __table_args__ = (
        UniqueConstraint('project_id', 'dataset_name', name='uq_dataset_project_name'),
    )
