from enum import Enum

class UserRole(str, Enum):
    ADMINISTRATOR = "Administrator"
    CONSUMER      = "Consummer"