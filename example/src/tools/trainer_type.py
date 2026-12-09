from enum import Enum

class TrainerType(str, Enum):
    """
    Тип техники обучения.

    Значения совпадают с `STPToolkit.enums.TrainerType` сервиса обучения.

    :cvar SFT: Supervised fine-tuning — стандартное обучение с учителем
    """
    SFT = "sft"
