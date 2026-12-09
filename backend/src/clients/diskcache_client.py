from .client_protocol import ClientProtocol
from diskcache import Index

from collections.abc import Hashable
from typing import Any

class DiskcacheClient(ClientProtocol):

    def __init__(
        self,
        working_dir:str
    ):
        self.__working_dir = working_dir
        self.__index = None

    def on_startup_initialization(self):
        try:
            self.__index = Index(self.__working_dir)
        except Exception as e:
            raise self.ClientUnreachableException(
                f'DiskcacheClient Initialization Exception: {e}'
            )

    def put(
        self,
        key: Hashable,
        value: Any
    ):
        if self.__index is not None:
            self.__index[key] = value
            return
        raise self.ClientNotInitializedException()


    def get(
            self,
            key: Hashable
        ):
            if self.__index is not None:
                return self.__index[key]
            raise self.ClientNotInitializedException()
        