from .app_core.system_state_app import SystemStateBaseApp
from .env_container import env_config
from .depends import (
    init_applications,
    shutdown_applications,
    fastapi_component,
    queue_consumer_component,
)

from loguru import logger
    
def on_startup():
    try:
        #Инициализация компонент, клиентов, и при необходимости сервисов
        init_applications()
    except Exception as e:
        logger.error(f'INIT ERROR: {e}')
        raise

def on_shutdown():
    try:
        shutdown_applications()
    except Exception as e:
        logger.error(f'SHUTDOWN ERROR: {e}')

markup_app = SystemStateBaseApp(
    api_host                       = env_config.api_host,
    api_port                       = env_config.api_port,
    fastapi_cmp                    = fastapi_component,
    on_startup_initialization_func = on_startup,
    on_shutdown_func               = on_shutdown,
    background_components           = [queue_consumer_component]
)
