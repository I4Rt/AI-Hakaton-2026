from .base_model import BaseModel
from src.tools.model_type import ModelType
from src.tools.conversion_mode import ConversionPlatform, ConversionMode
from src.tools.trainer_type import TrainerType
from src.tools.training_mode import TrainingMode
from src.tools.training_status import TrainingStatus

from sqlalchemy import Boolean, Column, Integer, DateTime, ForeignKey, func, text
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID, JSONB
import uuid


class ConversionModel(BaseModel):

    __tablename__  = 'quantized_model'

    id             = Column(UUID(as_uuid=True), primary_key = True, default = uuid.uuid4)
    
    user_id        = Column(
        UUID(as_uuid=True),
        ForeignKey('user_model.id', ondelete='CASCADE'),
        nullable = False,
        index    = True
    )

    model_id     = Column(
        UUID(as_uuid=True),
        ForeignKey('detection_model.id', ondelete='CASCADE'),
        nullable = False,
        index    = True
    )
    model_type     = Column(
        SAEnum(ModelType, name='training_model_type', values_callable=lambda e: [i.value for i in e]),
        nullable = False
    )

    conversion_mode     = Column(
        SAEnum(ConversionMode, name='conversion_mode', values_callable=lambda e: [i.value for i in e]),
        nullable = False
    )
    conversion_platform = Column(
        SAEnum(ConversionPlatform, name='conversion_platform', values_callable=lambda e: [i.value for i in e]),
        nullable = False
    )

    created_at     = Column(DateTime(timezone=True), nullable = False, server_default = func.now())
    updated_at     = Column(
        DateTime(timezone=True),
        nullable       = True
    )

    is_healthy = Column(
        Boolean,
        default=True,
        nullable=False
    )

    # Файл RKNN
    s3_file_id     = Column(
        UUID(as_uuid=True),
        ForeignKey('s3_file_model.id', ondelete='SET NULL'),
        nullable = True,
        index    = True
    )


    