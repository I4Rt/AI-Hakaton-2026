from src.tools.conversion_mode import ConversionMode, ConversionPlatform

from dataclasses import dataclass


@dataclass(frozen=True)
class ConversationModeInfo:
    """Режим для выбора на фронте: идентификатор и описание."""
    mode:        ConversionMode
    description: str


@dataclass(frozen=True)
class ConversationPreset:
    """Базовый пресет: режим и рекомендованное число эпох."""
    mode:     ConversionMode
    platform: ConversionPlatform = ConversionPlatform.RKNN #TODO: Проверить, что так работает (по примеру field в pydantic)


# Одно предложение для выбора режима на фронте.
CONVERSATION_MODE_DESCRIPTIONS: dict[ConversionMode, str] = {
    ConversionMode.PRECISION: (
        'Режим: FP32, simplify. \nМаксимальное сохранение точности модели. Подходит для флагманских устройств или для задач не требующих realtime.'
    ),
    ConversionMode.BALANCED: (
        'Режим: FP16, simplify. \nСбалансированная конвертация. Подходит для большинства устройств.'
    ),
    ConversionMode.SIMPLIFIED: (
        'Режим: INT8, simplify + dynamic. \nМинимальная точность, максимальная скорость. Подходит для низкопроизводительных устройств'
    ),
}
