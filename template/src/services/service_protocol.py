from typing import Protocol
from abc import abstractmethod

class ServiceProtocol(Protocol):

    class ServiceException(Exception):
        pass

    class ServiceNotInitolizedException(Exception):
        pass

    class AlreadyExistsException(ServiceException):
        pass

    class NotFoundException(ServiceException):
        pass

    class AuthenticationException(ServiceException):
        pass

    class AccessDeniedException(ServiceException):
        pass

    class ValidationException(ServiceException):
        pass

    class StorageException(ServiceException):
        pass

    class PaymentRequiredException(ServiceException):
        pass

    @abstractmethod
    def on_startup_initialization(self) -> None:
        pass
