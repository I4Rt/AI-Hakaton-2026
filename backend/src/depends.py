"""DI-контейнер приложения.

Порядок содержимого:
1. компоненты нижнего уровня — подключения, клиенты, репозитории, компоненты ядра;
2. сервисы — собираются композицией из объектов шага 1;
3. функции инициализации — задают хронологию старта:
   схема БД → подключения клиентов → сервисы → компоненты;
4. провайдеры (`get_*`) — отдают зависимости в роутеры через `Depends`.

Итоговые init-функции передаются в `app.py`.
Предметные сервисы добавляются по `RULES.md`: данные и агент — разные объекты.
`SMTPClient` в старте не создаётся: модуль импортирует `requests`, а этого пакета
в `requirements.txt` нет. Подключать почту только вместе с зависимостью.
"""

from .env_container import env_config

from src.app_core.app_components.fastapi_cmp import FastApiComponent
from src.app_core.app_components.consumer_cmp import QueueConsumerComponent

from src.clients.versitygw_client import VersityGWClient
from src.clients.redis_client import RedisClient
from src.clients.kafka_client import KafkaClient
from src.clients.diskcache_client import DiskcacheClient
from src.clients.ollama_client import OllamaClient

from src.services.data_service import DataService
from src.services.ai_agent_service import AiAgentService

from src.db.db_client import DBEngineHolder, DBSessionMaker

from loguru import logger
from redis import Redis

# --------------------------------------------------------------------------- #
# 1. Компоненты нижнего уровня                                                 #
# --------------------------------------------------------------------------- #

db_engine_holder = DBEngineHolder(
    host     = env_config.db_host,
    port     = env_config.db_port,
    db_name  = env_config.db_name,
    user     = env_config.db_user,
    password = env_config.db_pass
)
db_session_maker = DBSessionMaker(
    engine = db_engine_holder.get_engine()
)

# Репозитории добавляются сюда и в ORDERED_REPOS.
# Порядок кортежа — порядок внешних ключей: родительская таблица раньше дочерней.

ORDERED_REPOS = ()

s3_client = VersityGWClient(
    endpoint_url        = env_config.s3_endpoint_url,
    access_key          = env_config.s3_access_key,
    secret_key          = env_config.s3_secret_key,
    posix_root          = env_config.s3_posix_root,
    region              = env_config.s3_region,
    public_endpoint_url = env_config.s3_public_endpoint_url or None,
    default_bucket      = env_config.s3_default_bucket,
)

redis_client = RedisClient(
    redis_client = Redis(
        host     = env_config.redis_host,
        port     = env_config.redis_port,
        db       = env_config.redis_db,
        password = env_config.redis_password,
    )
)

kafka_client = KafkaClient(
    bootstrap_servers = env_config.kafka_bootstrap_servers,
    client_id         = env_config.kafka_client_id,
    username          = env_config.kafka_username,
    password          = env_config.kafka_password,
    security_protocol = env_config.kafka_security_protocol,
    sasl_mechanism    = env_config.kafka_sasl_mechanism,
)

diskcache_client = DiskcacheClient(
    working_dir = env_config.diskcache_dir
)

ollama_client = OllamaClient(
    base_url        = env_config.ollama_base_url,
    api_key         = env_config.ollama_api_key,
    model           = env_config.ollama_model,
    timeout_seconds = env_config.ollama_timeout_seconds,
)

fastapi_component = FastApiComponent(
    title = env_config.api_name
)

# Фоновые единицы работы передаются сюда кортежами (имя, callable() -> bool).
# Сам цикл живёт в QueueConsumerComponent — его не правят под конкретную очередь.
queue_consumer_component = QueueConsumerComponent(
    units = []
)

# --------------------------------------------------------------------------- #
# 2. Сервисы                                                                   #
# Сервис собирается здесь композицией клиентов и репозиториев.                #
# DataService, сервис ИИ и прочие сервисы — разные объекты и разные файлы.    #
# --------------------------------------------------------------------------- #

data_service = DataService()

ai_agent_service = AiAgentService(
    ollama_client = ollama_client,
    data_service  = data_service,
)

# --------------------------------------------------------------------------- #
# 3. Хронология инициализации                                                  #
# --------------------------------------------------------------------------- #

def init_storage():
    """Создание таблиц в БД (идемпотентно, в порядке внешних ключей)."""
    for repo in ORDERED_REPOS:
        repo.create_table()
    logger.info('Storage schema is ready.')

def init_clients():
    """Подключение внешних клиентов.

    Postgres обязателен (соединение создаётся при импорте модуля).
    S3, Redis, Kafka и Ollama на старте необязательны: их недоступность пишется
    в лог и не останавливает приложение. Diskcache обязателен.
    """
    try:
        s3_client.on_startup_initialization()
        s3_client.ensure_bucket(env_config.s3_default_bucket)
        logger.info('VersityGW client is ready.')
    except Exception as e:
        logger.warning(f'VersityGW is unavailable, continuing without object storage: {e}')

    try:
        redis_client.on_startup_initialization()
        logger.info('Redis client is ready.')
    except Exception as e:
        logger.warning(f'Redis is unavailable, continuing without cache: {e}')

    try:
        kafka_client.on_startup_initialization()
        logger.info('Kafka client is ready.')
    except Exception as e:
        logger.warning(f'Kafka is unavailable, continuing without queue: {e}')

    try:
        ollama_client.on_startup_initialization()
        logger.info('Ollama client is ready.')
    except Exception as e:
        logger.warning(f'Ollama is unavailable, continuing without model: {e}')

    diskcache_client.on_startup_initialization()
    logger.info('Diskcache client is ready.')

def init_services():
    """Инициализация сервисов бизнес-логики.

    Схема БД и клиенты к этому моменту уже прошли свой старт.
    """
    data_service.on_startup_initialization()
    ai_agent_service.on_startup_initialization()
    logger.info('Domain services are ready.')

def init_components():
    """Инициализация компонент ядра: обработка ошибок и регистрация роутеров.

    Импорт роутеров — только внутри этой функции. Роутер зависит от провайдеров
    этого модуля, импорт на уровне файла создаёт цикл.
    """
    from src.api.errors import register_exception_handlers

    register_exception_handlers(fastapi_component)

    # CORS открыт целиком. allow_origin_regex='.*' отражает Origin
    # и остаётся совместимым с credentials.
    from fastapi.middleware.cors import CORSMiddleware
    fastapi_component.add_middleware(
        CORSMiddleware,
        allow_origin_regex = '.*',
        allow_credentials  = True,
        allow_methods      = ['*'],
        allow_headers      = ['*'],
        expose_headers     = ['*'],
        max_age            = 86400,
    )
    logger.info('CORS enabled: fully open (all origins/methods/headers, credentials allowed).')

    fastapi_component.on_startup_initialization(
        routers_list = []
    )
    queue_consumer_component.on_startup_initialization()
    logger.info('FastAPI component is ready.')

def init_applications():
    """Полная инициализация приложения в порядке зависимостей."""
    init_storage()
    init_clients()
    init_services()
    init_components()
    logger.info('Application initialization complete.')

def shutdown_applications():
    """Освобождение ресурсов при остановке."""
    db_engine_holder.get_engine().dispose()
    logger.info('Application resources released.')

# --------------------------------------------------------------------------- #
# 4. Провайдеры для роутеров                                                   #
# Один провайдер на сервис. Роутер получает сервис только через Depends.      #
# --------------------------------------------------------------------------- #

def get_data_service() -> DataService:
    return data_service

def get_ai_agent_service() -> AiAgentService:
    return ai_agent_service
