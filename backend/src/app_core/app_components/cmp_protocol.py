from typing import Protocol
from abc import abstractmethod


    
    
class ComponentProtocol(Protocol):
    
    class ComponentInitializedException(Exception):
        pass
    