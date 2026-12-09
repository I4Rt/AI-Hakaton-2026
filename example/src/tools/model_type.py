from enum import Enum

class ModelType(str, Enum):
    """Тип обучаемой модели.

    Пока поддерживается только YOLOv5-s; enum расширяется по мере
    добавления новых архитектур/размеров.
    """
    YOLOV5_S = 'YOLOv5-s'
