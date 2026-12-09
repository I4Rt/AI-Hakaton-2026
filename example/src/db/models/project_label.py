from .base_model import BaseModel

from sqlalchemy import Column, String, Integer, ForeignKey, UniqueConstraint, CheckConstraint
from sqlalchemy.dialects.postgresql import UUID
import uuid

# Предел числа классов в проекте: в свободный доступ отдаётся предобученная YOLO
# на 80 базовых классах, поэтому размечать больше 80 классов не разрешаем.
MAX_PROJECT_LABELS = 80
DEFAULT_LABEL_COLOR = '0000FF'  # синий; нужен и как server_default для ALTER на непустой таблице

class ProjectLabel(BaseModel):

    __tablename__     = 'project_label'

    id                = Column(UUID(as_uuid=True), primary_key = True, default = uuid.uuid4)

    project_id        = Column(
        UUID(as_uuid=True),
        ForeignKey('project_model.id', ondelete='CASCADE'),
        nullable = False,
        index    = True
    ) 

    label_name        = Column(String(128), nullable = False)
    label_index       = Column(Integer,     nullable = False) # == category_id в COCO-разметке; назначается автоматически
    label_color       = Column(
        String(6),
        nullable       = False,
        default        = DEFAULT_LABEL_COLOR,
        server_default = DEFAULT_LABEL_COLOR,
    ) # hex RGB без #; по умолчанию синий

    __table_args__ = (
        UniqueConstraint('project_id', 'label_index', name='uq_project_label_index'),
        UniqueConstraint('project_id', 'label_name',  name='uq_project_label_name'),
        CheckConstraint(
            f'label_index >= 0 AND label_index < {MAX_PROJECT_LABELS}',
            name='ck_project_label_index_range'
        ),
    )
