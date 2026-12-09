"""DTO для интеграции обучения.

Разделены на группы:
1. Сообщения ПРЯМОЙ очереди (training-tasks) — что уходит в сервис обучения.
2. Сообщения ОБРАТНОЙ очереди (training-feedback) — что приходит поэтапно.
3. Доменные/запросные DTO — обученная модель (она же задача обучения) из БД.
4. HTTP-шлюз доступности и снимок для WebSocket.

Контракт очередей совпадает с `stp-trainer/src/dto/training_dto.py`.
Все поля сериализуются в JSON для Kafka через `model_dump_json()`.
"""
from .api_core_dto import BaseResponseDTO
from src.tools.markup_type import MarkupType
from src.tools.model_type import ModelType
from src.tools.trainer_type import TrainerType
from src.tools.training_mode import TrainingMode, DEFAULT_TRAINING_MODE
from src.tools.training_status import TrainingStatus

from src.tools.train_mode_preset import TrainModeInfo, TrainPreset
from src.tools.model_action import ModelAction

from pydantic import BaseModel, Field, ConfigDict
from datetime import datetime
from enum import Enum
from typing import Any
from uuid import UUID


# --------------------------------------------------------------------------- #
# 1. Прямая очередь: training-tasks (основная система -> сервис обучения)      #
# --------------------------------------------------------------------------- #

class DatasetItemDTO(BaseModel):
    """Один элемент датасета для сервиса обучения.

    `path`        — ключ объекта в бакете изображений (`S3_DEFAULT_BUCKET`),
                    сервис обучения читает его с общего POSIX-диска VersityGW.
    `markup`      — разметка COCO этого изображения (JSON-объект).
    `markup_type` — часть выборки: TRN / VAL / TST.
    Прочие COCO-поля допускаются как есть (`extra='allow'`).
    """
    model_config = ConfigDict(extra='allow')

    path:        str
    markup:      dict[str, Any] = Field(default_factory=dict)
    markup_type: MarkupType     = Field(default=MarkupType.TRAIN)


class TrainingTaskMessageDTO(BaseModel):
    """Сообщение в очередь training-tasks."""
    task_id:       UUID
    model:          ModelType
    train_type:     TrainerType
    train_mode:     TrainingMode
    start_epoch:    int                  = Field(ge=0, default=0     )
    epochs:         int                  = Field(gt=0                )
    dataset:        list[DatasetItemDTO] = Field(default_factory=list)
    train_params:   dict[str, Any]       = Field(default_factory=dict)

    last_action_id: UUID
    weights_path:   str | None           = Field(default=None)


# --------------------------------------------------------------------------- #
# 2. Обратная очередь: training-feedback (сервис обучения -> основная система) #
# --------------------------------------------------------------------------- #

class ResourceUsageDTO(BaseModel):
    """Сырые метрики ресурсов за этап (тариф в токены применяем у себя)."""
    gpu_seconds: float = Field(ge=0)
    vram_mb:     float = Field(ge=0)


class CheckpointDTO(BaseModel):
    """Актуальный чекпоинт модели на момент этапа (`.pt` в бакете моделей VersityGW)."""
    s3_link:    str
    posix_path: str


class TrainingFeedbackMessageDTO(BaseModel):
    """Сообщение из очереди training-feedback (по одному на каждый этап)."""
    task_id:      UUID
    stage_index:  int = Field(ge=0)            # сколько эпох пройдено нарастающим итогом
    total_epochs: int | None = Field(default=None)
    status:       TrainingStatus
    checkpoint:   CheckpointDTO | None = Field(default=None)   # None при FAILED
    resources:    ResourceUsageDTO
    metrics:      dict[str, Any] = Field(default_factory=dict)  # метрики валидации последней эпохи этапа


# --------------------------------------------------------------------------- #
# 3. Доменные / запросные DTO                                                 #
# --------------------------------------------------------------------------- #

class TrainingStartDTO(BaseModel):
    """Тело POST запуска обучения: датасет берётся из URL.

    `epochs` обязателен и не берётся из режима: рекомендованные значения
    фронт получает из `GET .../model/train-presets`.
    """
    model:        ModelType
    train_type:   TrainerType    = Field(default=TrainerType.SFT      )
    train_mode:   TrainingMode   = Field(default=DEFAULT_TRAINING_MODE)
    epochs:       int            = Field(gt=0                         )
    train_params: dict[str, Any] = Field(default_factory=dict         )

class TrainingRestartDTO(BaseModel):
    train_type:   TrainerType    | None = Field(                      default=None) # None means previous run value
    train_mode:   TrainingMode   | None = Field(                      default=None) # None means previous run value
    epochs:       int            | None = Field(gt=0,                 default=None) # None means previous run value
    train_params: dict[str, Any] | None = Field(default=None)

class TrainingContinueDTO(BaseModel):
    epochs:       int            = Field(gt=0)

class TrainingStopDTO(BaseModel):
    pass
    
class MetricsStageDTO(BaseModel):
    """Метрики одного этапа обучения."""
    stage_index: int
    metrics:     dict[str, Any] = Field(default_factory=dict)
    at:          datetime | None = Field(default=None)


class DetectionModelDTO(BaseModel):
    """Обученная модель (она же задача обучения) вместе с местоположением файла весов.

    Внутреннее представление: `id` — `task_id` очередей и шлюза.
    """
    id:              UUID
    user_id:         UUID
    dataset_id:      UUID
    model_type:      ModelType
    train_type:      TrainerType
    train_mode:      TrainingMode
    train_params:    dict[str, Any] | None
    status:          TrainingStatus
    epochs_done:     int
    epochs_target:   int
    tokens_spent:    int
    metrics:         dict[str, Any] | None
    metrics_history: list[MetricsStageDTO] = Field(default_factory=list)
    s3_file_id:      UUID | None = Field(default=None)
    s3_bucket:       str | None  = Field(default=None)
    s3_key:          str | None  = Field(default=None)
    s3_link:         str | None  = Field(default=None)
    s3_posix:        str | None  = Field(default=None)
    created_at:      datetime
    updated_at:      datetime
    last_action_id:  UUID


class TrainingModelPublicDTO(BaseModel):
    """Модель для пользователя: POSIX-путь и ключ файла скрыты, ссылка — presigned HTTPS.

    `id` — он же `task_id` для остановки обучения (`/service/training/tasks/{id}/stop`).
    """
    id:              UUID
    user_id:         UUID
    dataset_id:      UUID
    model_type:      ModelType
    train_type:      TrainerType
    train_mode:      TrainingMode
    train_params:    dict[str, Any] | None
    status:          TrainingStatus
    epochs_done:     int
    epochs_target:   int
    tokens_spent:    int
    metrics:         dict[str, Any] | None
    metrics_history: list[MetricsStageDTO] = Field(default_factory=list)
    s3_link:         str | None = Field(default=None)   # None — чекпоинта ещё нет
    created_at:      datetime
    updated_at:      datetime


class TrainingModelResponseDTO(BaseResponseDTO):
    model: TrainingModelPublicDTO | None = Field(default=None)


class TrainingModelListResponseDTO(BaseResponseDTO):
    models: list[TrainingModelPublicDTO] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# 4. Управление обучением (HTTP-шлюз доступности) и WebSocket                  #
# --------------------------------------------------------------------------- #

class GateAction(str, Enum):
    """Решение шлюза для сервиса обучения перед следующим этапом."""
    CONTINUE = 'CONTINUE'   # задача активна — запускаем следующий этап
    WAIT     = 'WAIT'       # устарело: шлюз больше не ждёт учёт этапа и баланс
    STOP     = 'STOP'       # задача завершена (пользователем/системно) — убрать из очереди


class TaskGateResponseDTO(BaseModel):
    """Ответ шлюза `GET /service/training/tasks/{id}/gate`."""
    task_id: UUID
    status:  TrainingStatus
    balance: int
    action:  GateAction


class UserTrainingStatusDTO(BaseModel):
    """Снимок для WebSocket `user/status`: баланс и модели (обучения) с метриками.

    Если моделей нет — `models` пустой список.
    """
    user_id: UUID
    balance: int
    models:  list[TrainingModelPublicDTO] = Field(default_factory=list)

# --------------------------------------------------------------------------- #
# 5. Пересеты для обучения                                                    #
# --------------------------------------------------------------------------- #

class TrainPresetsResponseDTO(BaseResponseDTO):
    """Режимы обучения и базовые пресеты «режим + рекомендованное число эпох»."""
    modes:   list[TrainModeInfo]
    presets: list[TrainPreset]