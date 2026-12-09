from enum import Enum

class ConversionMode(str, Enum):
    """
    Режим точности/подготовки при конвертации.
    Задаёт целевой числовой формат весов при экспорте модели.

    Значения совпадают с `STPToolkit.enums.ConversionMode` сервиса обучения.

    :cvar PRECISION: Максимальное сохранение точности модели
    :cvar BALANCED: Сбалансированная конвертация
    :cvar SIMPLIFIED: Минимальная точность, максимальная скорость
    """
    PRECISION  = "precision"    # FP32, simplify — эталон
    BALANCED   = "balanced"     # FP16, simplify — компромисс
    SIMPLIFIED = "simplified"   # INT8, simplify + dynamic — для edge

class ConversionPlatform(str, Enum):
    """
    Целевая платформа/рантайм для инференса.
    Определяет формат и среду, под которые выполняется конвертация (экспорт) модели.

    :cvar ONNX: Экспорт в формат ONNX для кросс-платформенного инференса
    :cvar RKNN: Экспорт в формат RKNN для устройств RADXA
    """
    ONNX = "onnx"
    RKNN = "rknn"