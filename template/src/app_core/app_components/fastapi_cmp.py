from fastapi.applications import AppType
from fastapi import FastAPI, APIRouter

from .cmp_protocol import ComponentProtocol

class FastApiComponent(FastAPI, ComponentProtocol):
    def __init__(
            self: AppType,
            *args,
            **kwargs
    ):
        super().__init__(*args, **kwargs)


    def on_startup_initialization(
        self,
        routers_list:list[APIRouter]
        ):
        try:
            for router in routers_list:
                self.include_router(
                    router
                )
            
        except Exception as e:
            raise self.ComponentInitializedException(
                f'FastApiApp init exception: {e}'
            )

