from src.app_core.app_components.fastapi_cmp import FastApiComponent
from .app_protocol import SystemStateBaseAppProtocol
from typing import Callable
import asyncio
import uvicorn

class SystemStateBaseApp(SystemStateBaseAppProtocol):
    
    def __init__(
        self,   
        api_host:str,
        api_port:int,
        fastapi_cmp: FastApiComponent,
        on_startup_initialization_func:Callable,
        on_shutdown_func:Callable,
        background_components:list|None = None
        ):
            self.__api_host                       = api_host
            self.__api_port                       = api_port
            self.__api_cmp                        = fastapi_cmp
            self.__on_startup_initialization_func = on_startup_initialization_func
            self.__on_shutdown_func               = on_shutdown_func
            # Фоновые компоненты-демоны: у каждого есть async run() и request_stop().
            self.__background_components           = background_components or []

            
            
    def init(
        self
        ):
        self.__on_startup_initialization_func()

    def start_app(self):
        try:
            asyncio.run(
                self.__startup_pipeline()
            )
        except KeyboardInterrupt:
            print('Stopping application...')
        finally:
            self.__on_shutdown_func()
            print('Stopped.')
    
    async def __startup_pipeline(self):
        # uvicorn + фоновые демоны запускаются в одном событийном цикле.
        server_task     = asyncio.create_task(self.__run_fastapi())
        component_tasks = [
            asyncio.create_task(component.run())
            for component in self.__background_components
        ]
        try:
            # uvicorn сам обрабатывает SIGINT/SIGTERM и завершает serve().
            await server_task
        finally:
            # Сервер остановлен — гасим демоны и дожидаемся их выхода.
            for component in self.__background_components:
                component.request_stop()
            if component_tasks:
                await asyncio.gather(*component_tasks, return_exceptions=True)

    async def __run_fastapi(self):
        config = uvicorn.Config(
            self.__api_cmp, 
            host = self.__api_host,
            port = self.__api_port
        )
        server = uvicorn.Server(config)
        await server.serve()
