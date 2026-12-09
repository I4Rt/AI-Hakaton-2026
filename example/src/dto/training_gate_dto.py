from pydantic import BaseModel, Field
from typing import Literal
from uuid import UUID

from src.tools.gate_responce_status import GateReportStatus

IoUThresholdKey = Literal["50", "55", "60", "65", "70", "75", "80", "85", "90", "95"]


class MetricGridDTO(BaseModel):
    pr:  dict[IoUThresholdKey, float]  # Precision
    rc:  dict[IoUThresholdKey, float]  # Recall
    f1:  dict[IoUThresholdKey, float]  # F1-score
    tpr: dict[IoUThresholdKey, float]  # True Positive Rate (conf=0.25)
    fnr: dict[IoUThresholdKey, float]  # False Negative Rate (conf=0.25)
    iou: dict[IoUThresholdKey, float]  # Mean IoU по TP
    lrp: dict[IoUThresholdKey, float]  # Localization Recall Precision [0..1]
    map: dict[IoUThresholdKey, float]  # Average Precision


class TrainingMetricsDTO(BaseModel):
    mean:      MetricGridDTO
    weighted:  MetricGridDTO
    per_class: dict[str, MetricGridDTO]


class TrainingGateRequestDTO(BaseModel):
    task_id:        UUID
    last_action_id: UUID
    last_epoch:     int = Field(ge=0)
    status:         GateReportStatus
    context:        str | None = None

    # Поля чекпоинта (заполнены при status == OK)
    checkpoint_posix: str | None = None
    checkpoint_link:  str | None = None

    # Benchmark fields (вычислительные ресурсы за чанк)
    gpu_seconds:    float = Field(default=0.0, ge=0)
    vram_mb:        float = Field(default=0.0, ge=0)

    # Строго типизированные метрики валидации чанка (заполнены при status == OK)
    metrics:        TrainingMetricsDTO | None = None

class TaskStateCheckResponseDTO(BaseModel):
    task_id:        UUID
    last_action_id: UUID
