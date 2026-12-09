"""Режимы обучения (`train_mode`) и базовые пресеты «режим + число эпох».

Три независимые сущности:
- режим — стратегия обучения (`TrainingMode`), для фронта — с описанием;
- число эпох — отдельное обязательное поле запуска (`TrainingStartDTO.epochs`);
- пресет — рекомендованная пара «режим + число эпох», которую фронт может
  предложить пользователю. Запуск по пресету не принимается: фронт передаёт
  и режим, и эпохи явно.

Рекомендованные эпохи совпадают с `YOLOTrainer.build_config` use-case тренера
STPToolkit (`STPToolkit/training/impl/yolo_sft.py`). Параметры стратегии
режима (`freeze`) применяет сервис обучения и здесь не хранятся.
"""
from src.tools.training_mode import TrainingMode

from dataclasses import dataclass


@dataclass(frozen=True)
class TrainModeInfo:
    """Режим для выбора на фронте: идентификатор и описание."""
    mode:        TrainingMode
    description: str


@dataclass(frozen=True)
class TrainPreset:
    """Базовый пресет: режим и рекомендованное число эпох."""
    mode:   TrainingMode
    epochs: int


# Одно предложение для выбора режима на фронте.
TRAIN_MODE_DESCRIPTIONS: dict[TrainingMode, str] = {
    TrainingMode.QUICK_PROBE: (
        'Короткий прогон, чтобы проверить, что данные и процесс обучения запускаются корректно.'
    ),
    TrainingMode.FROZEN_BACKBONE: (
        'Обучается только голова модели при замороженной основе — быстрее и бережнее к уже обученным весам.'
    ),
    TrainingMode.FULL_FINETUNE: (
        'Дообучаются все слои модели, чтобы максимально подстроить её под ваш датасет.'
    ),
}


# TODO: заменить на структуру из STPToolkit, когда она появится в пакете.
# Источник значений — YOLOTrainer.build_config (use-case yolo_sft).
TRAIN_PRESET_EPOCHS: dict[TrainingMode, int] = {
    TrainingMode.QUICK_PROBE:     5,
    TrainingMode.FROZEN_BACKBONE: 10,
    TrainingMode.FULL_FINETUNE:   20,
}


def recommended_epochs(mode: TrainingMode) -> int:
    """Рекомендованное число эпох базового пресета режима.

    :raises ValueError: для режима нет пресета
    """
    try:
        return TRAIN_PRESET_EPOCHS[mode]
    except KeyError:
        known = sorted(item.value for item in TRAIN_PRESET_EPOCHS)
        raise ValueError(
            f'Для режима «{mode.value}» не задан пресет. Доступно: {known}'
        ) from None


def list_train_modes() -> list[TrainModeInfo]:
    """Все режимы, доступные для выбора, с описанием."""
    return [
        TrainModeInfo(mode=mode, description=description)
        for mode, description in TRAIN_MODE_DESCRIPTIONS.items()
    ]


def list_train_presets() -> list[TrainPreset]:
    """Базовые пресеты «режим + рекомендованное число эпох»."""
    return [
        TrainPreset(mode=mode, epochs=epochs)
        for mode, epochs in TRAIN_PRESET_EPOCHS.items()
    ]
