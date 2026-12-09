from .base_model import BaseModel
from src.tools.markup_type import MarkupType


from sqlalchemy import Column, DateTime, ForeignKey, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy import Enum
import uuid

# Пустая разметка по умолчанию: файл присутствует в датасете, но ещё не размечен.
EMPTY_MARKUP = {'annotations': []}

class MarkupModel(BaseModel):

    __tablename__  = 'markup_model'

    id             = Column(UUID(as_uuid=True), primary_key = True, default = uuid.uuid4)

    s3_file_id     = Column(
        UUID(as_uuid=True),
        ForeignKey('s3_file_model.id', ondelete='CASCADE'),
        nullable = False,
        index    = True
    )

    dataset_id     = Column(
        UUID(as_uuid=True),
        ForeignKey('dataset_model.id', ondelete='CASCADE'),
        nullable = False,
        index    = True
    )

    # JSONB (а не String): валидация синтаксиса на стороне БД, индексация и запросы
    # по содержимому разметки без десериализации в приложении.
    labels_json    = Column(
        JSONB,
        nullable       = False,
        default        = lambda: dict(EMPTY_MARKUP),
        server_default = text("'{\"annotations\": []}'::jsonb")
    )

    created_at     = Column(DateTime(timezone=True), nullable = False, server_default = func.now())
    updated_at     = Column(
        DateTime(timezone=True),
        nullable       = False,
        server_default = func.now(),
        onupdate       = func.now()
    )

    markup_type    = Column(
        Enum(MarkupType, name='markup_type', values_callable=lambda e: [i.value for i in e]),
        nullable       = False,
        default        = MarkupType.TRAIN,
        server_default = MarkupType.TRAIN.value
    )

    __table_args__ = (
        # Один и тот же файл может входить в датасет только один раз
        UniqueConstraint('dataset_id', 's3_file_id', name='uq_markup_dataset_file'),
    )
