from enum import Enum

class MLTask(str, Enum):
    DETECTION        = 'DET'
    SEGMENTATION     = 'SEG'
    DEPTH_ESTIMATION = 'MDE'