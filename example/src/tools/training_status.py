from enum import Enum

class TrainingStatus(str, Enum):
    """Статус задачи обучения.

    QUEUED         — задача создана и отправлена в очередь training-tasks.
    RUNNING        — сервис обучения прислал промежуточный этап (обратная очередь).
    COMPLETED      — обучение завершено успешно.
    FAILED         — обучение завершилось ошибкой.
    STOPPED_BY_USER — пользователь завершил задачу досрочно.
    """
    QUEUED                 = 'QUEUED'
    RUNNING                = 'RUNNING'
    COMPLETED              = 'COMPLETED'
    FAILED                 = 'FAILED'
    QUEUED_STOPPED_BY_USER = 'QUEUED_STOPPED_BY_USER'
    STOPPED_BY_USER        = 'STOPPED_BY_USER'


# Статусы, при которых обучение окончено: шлюз отвечает STOP, фидбэк их не перетирает.
STATIC_TRAINING_STATUSES = (
    TrainingStatus.COMPLETED,
    TrainingStatus.FAILED,
    TrainingStatus.STOPPED_BY_USER,
)
