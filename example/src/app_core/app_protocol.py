from typing import Protocol
from abc import abstractmethod


    
    
class SystemStateBaseAppProtocol(Protocol):
    
    class ServiceInitializationError(Exception):
        pass
    
    class ServiceNotInitializedException(Exception):
        pass
    
    class WorkingThreadDuplicateException(ServiceInitializationError):
        pass
    
    @abstractmethod
    def init(self) -> None:
        pass
    