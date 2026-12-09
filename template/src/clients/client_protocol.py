from typing import Protocol
from abc import abstractmethod

class ClientProtocol(Protocol):
    
    class ClientUnreachableException(Exception):
        pass

    class BadClientResponceException(Exception):
        pass
    
    class ClientUnmatchedException(Exception):
        pass

    class ClientNotInitializedException(Exception):
            pass
    
    @abstractmethod
    def on_startup_initialization(self) -> None:
        pass

