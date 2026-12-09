from enum import Enum

class ContentType(str, Enum):
    IMAGE = "Image" # исходные изображения датасетов
    MODEL = "Model" # обученные/квантованные модели (второй этап)
    CONVERSION = "Conversion"
