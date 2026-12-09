from enum import Enum

class GateReportStatus(str, Enum):
    OK                    = "OK"
    ERROR                 = "ERROR"
    LAST_ACTION_MISSMATCH = "LAST_ACTION_MISSMATCH"