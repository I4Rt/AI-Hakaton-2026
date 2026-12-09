from typing import Protocol
from abc import abstractmethod

class RepoProtocol(Protocol):

    class RepoException(Exception):
        pass

    class EntityAlreadyExistsException(RepoException):
        pass

    class EntityNotFoundException(RepoException):
        pass

    @abstractmethod
    def create_table(self) -> None:
        pass
