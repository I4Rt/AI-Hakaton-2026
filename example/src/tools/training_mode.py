from enum import Enum

class TrainingMode(str, Enum):
    """
    Режим (стратегия) обучения модели — пресет тренера сервиса обучения.

    Значения совпадают с `STPToolkit.enums.TrainingMode` сервиса обучения.

    :cvar FROZEN_BACKBONE: Обучение только «головы» при замороженном backbone — быстрый и щадящий режим
    :cvar FULL_FINETUNE: Полное дообучение всех слоёв модели
    :cvar QUICK_PROBE: Минимальный прогон для проверки, что данные и пайплайн корректны
    """
    FROZEN_BACKBONE = "frozen_backbone"
    FULL_FINETUNE   = "full_finetune"
    QUICK_PROBE     = "quick_probe"

# Режим по умолчанию: в API запуска и server_default для уже существующих задач.
DEFAULT_TRAINING_MODE = TrainingMode.FROZEN_BACKBONE
