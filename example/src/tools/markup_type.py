from enum import Enum

class MarkupType(str, Enum):
    TEST  = 'TST'
    VALID = 'VAL'
    TRAIN = 'TRN'