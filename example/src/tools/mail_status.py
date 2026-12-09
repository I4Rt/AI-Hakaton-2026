from enum import Enum

class MailStatus(str, Enum):
    EXIST   = "EXIST"
    CREATED = 'CREATED'

class MailCodeStatus(str, Enum):
    EXPIRE    = "EXPIRE"
    MISSMATCH = "MISSMATCH"
    ACCEPTED  = "ACCEPTED"