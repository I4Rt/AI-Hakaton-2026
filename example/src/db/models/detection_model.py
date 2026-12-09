from .base_model import BaseModel
from src.tools.model_type import ModelType
from src.tools.trainer_type import TrainerType
from src.tools.training_mode import TrainingMode
from src.tools.training_status import TrainingStatus

from sqlalchemy import Column, Integer, DateTime, ForeignKey, func, text
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID, JSONB
import uuid


class DetectionModel(BaseModel):
    """Обученная модель по датасету — она же задача обучения.

    - `id` — сквозной `task_id` очередей training-tasks / training-feedback и
      HTTP-шлюза. Сервис обучения пишет прогон в `{S3_MODELS_BUCKET}/{id}/run/...`,
      поэтому все файлы прогона модели лежат под префиксом `{id}/`.
    - Местоположение файла `.pt` (POSIX-путь, ссылка, ключ, бакет) хранится в
      `S3FileModel` (`content_type = MODEL`), здесь — только ссылка на него.
      До первого чекпоинта ссылки нет.
    - Привязана к датасету: один датасет включает много моделей. Владелец
      (`user_id`) — тот, кому списываются токены.
    - Обновляется после каждого этапа (порции эпох) из обратной очереди
      training-feedback: метрики последнего этапа, история метрик по этапам,
      статус и число пройденных эпох.
    - Статус: в процессе / окончено — окончено, когда пройдены все эпохи
      (`COMPLETED`), либо обучение прервано (`FAILED` / `STOPPED_BY_USER`).
      `WAITING_TOKENS` — устаревший статус поэтапной оплаты, шлюз его больше не ставит.
    - `epochs_done` — учтённые эпохи: по ним шлюз понимает, что этап обработан.
    - `epochs_target` — длина прогона, обязательное число эпох из запроса запуска
      (от режима не зависит).
    - `tokens_spent` — стоимость обучения, списанная с владельца при запуске.
      Обнуляется при возврате токенов, если обучение не выполнилось (`FAILED`).
    - Формат обучения: `train_type` (`TrainerType`) и `train_mode` (`TrainingMode`).
    """

    __tablename__  = 'detection_model'

    id             = Column(UUID(as_uuid=True), primary_key = True, default = uuid.uuid4)

    user_id        = Column(
        UUID(as_uuid=True),
        ForeignKey('user_model.id', ondelete='CASCADE'),
        nullable = False,
        index    = True
    )

    dataset_id     = Column(
        UUID(as_uuid=True),
        ForeignKey('dataset_model.id', ondelete='CASCADE'),
        nullable = False,
        index    = True
    )

    # Файл весов (.pt) в VersityGW. Удаление файла не удаляет модель с метриками.
    s3_file_id     = Column(
        UUID(as_uuid=True),
        ForeignKey('s3_file_model.id', ondelete='SET NULL'),
        nullable = True,
        index    = True
    )

    #TODO: Create field "base model" (пока что были только YOLOv5n)

    model_type     = Column(
        SAEnum(ModelType, name='training_model_type', values_callable=lambda e: [i.value for i in e]),
        nullable = False
    )
    train_type     = Column(
        SAEnum(TrainerType, name='trainer_type', values_callable=lambda e: [i.value for i in e]),
        nullable = False
    )
    train_mode     = Column(
        SAEnum(TrainingMode, name='training_mode', values_callable=lambda e: [i.value for i in e]),
        nullable = False
    )
    train_params   = Column(JSONB, nullable = True)

    status         = Column(
        SAEnum(TrainingStatus, name='training_status', values_callable=lambda e: [i.value for i in e]),
        nullable       = False,
        default        = TrainingStatus.QUEUED,
        server_default = TrainingStatus.QUEUED.value
    )

    last_action_id = Column(UUID(as_uuid=True), unique=True)

    epochs_done    = Column(Integer, nullable = False, default = 0, server_default = '0')  # пройдено эпох
    epochs_target  = Column(Integer, nullable = False)                                     # длина прогона
    tokens_spent   = Column(Integer, nullable = False, default = 0, server_default = '0')  # затраченная стоимость

    # Метрики последнего этапа и история по этапам: [{stage_index, metrics, at}, ...].
    metrics         = Column(JSONB, nullable = True)
    metrics_history = Column(
        JSONB,
        nullable       = False,
        default        = list,
        server_default = text("'[]'::jsonb")
    )

    created_at     = Column(DateTime(timezone=True), nullable = False, server_default = func.now())
    updated_at     = Column(
        DateTime(timezone=True),
        nullable       = False,
        server_default = func.now(),
        onupdate       = func.now()
    )
