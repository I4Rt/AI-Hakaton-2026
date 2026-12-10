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
from src.clients.device_client import DeviceClient
from src.clients.ollama_client import OllamaClient
from src.clients.hesk_client import HeskClient

from src.db.db_client import DBEngineHolder, DBSessionMaker
from src.db.repos.form_field_repo import FormFieldRepo
from src.db.repos.form_repo import FormRepo
from src.db.repos.hesk_delivery_repo import HeskDeliveryRepo
from src.db.repos.system_setting_repo import SystemSettingRepo
from src.db.repos.ticket_attachment_repo import TicketAttachmentRepo
from src.db.repos.ticket_repo import TicketRepo
from src.services.ai_agent_service import AiAgentService
from src.services.auth_service import AuthService
from src.services.data_service import DataService, TICKET_OPTION_DEFAULTS
from src.services.device_service import DeviceService
from src.services.hesk_delivery_service import HeskDeliveryService

from loguru import logger
from redis import Redis
from sqlalchemy import text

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

form_repo = FormRepo(db_session_maker, db_engine_holder)
form_field_repo = FormFieldRepo(db_session_maker, db_engine_holder)
ticket_repo = TicketRepo(db_session_maker, db_engine_holder)
ticket_attachment_repo = TicketAttachmentRepo(db_session_maker, db_engine_holder)
system_setting_repo = SystemSettingRepo(db_session_maker, db_engine_holder)
hesk_delivery_repo = HeskDeliveryRepo(db_session_maker, db_engine_holder)

ORDERED_REPOS = (form_repo, form_field_repo, ticket_repo, ticket_attachment_repo, system_setting_repo, hesk_delivery_repo)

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

device_client = DeviceClient()

ollama_client = OllamaClient(
    base_url               = env_config.ollama_base_url,
    api_key                = env_config.ollama_api_key,
    model                  = env_config.ollama_model,
    timeout_seconds        = env_config.ollama_timeout_seconds,
    probe_timeout_seconds  = env_config.ollama_probe_timeout_seconds,
    temperature            = env_config.ollama_temperature,
    num_ctx                = env_config.ollama_num_ctx,
    num_predict            = env_config.ollama_num_predict,
    keep_alive             = env_config.ollama_keep_alive,
    think                  = env_config.ollama_think,
    max_concurrent         = env_config.ollama_max_concurrent,
)

fastapi_component = FastApiComponent(
    title = env_config.api_name
)

# --------------------------------------------------------------------------- #
# 2. Сервисы                                                                   #
# Сервис собирается здесь композицией клиентов и репозиториев.                #
# DataService, сервис ИИ и прочие сервисы — разные объекты и разные файлы.    #
# --------------------------------------------------------------------------- #

data_service = DataService(
    form_repo, form_field_repo, ticket_repo, ticket_attachment_repo, system_setting_repo, db_session_maker,
    hesk_delivery_repo=hesk_delivery_repo if env_config.hesk_bridge_url else None,
)
hesk_delivery_service = (
    HeskDeliveryService(
        HeskClient(
            env_config.hesk_bridge_url, env_config.hesk_bridge_token.get_secret_value(),
            env_config.hesk_timeout_seconds,
        ),
        hesk_delivery_repo, ticket_repo, db_session_maker,
    )
    if env_config.hesk_bridge_url else None
)
queue_consumer_component = QueueConsumerComponent(
    units=[('hesk_delivery', hesk_delivery_service.deliver_next)] if hesk_delivery_service else [],
)
ai_agent_service = AiAgentService(
    ollama_client                   = ollama_client,
    data_service                    = data_service,
    max_retries                     = env_config.ai_max_retries,
    max_stagnation_iterations       = env_config.ai_max_stagnation_iterations,
    max_classification_iterations   = env_config.ai_max_classification_iterations,
    max_field_iterations            = env_config.ai_max_field_iterations,
    debug                           = env_config.ai_debug,
)
auth_service = AuthService(
    secret=env_config.jwt_secret.get_secret_value() if env_config.jwt_secret is not None else None,
    ttl_seconds=env_config.jwt_ttl_seconds,
)
device_service = DeviceService(device_client)

# --------------------------------------------------------------------------- #
# 3. Хронология инициализации                                                  #
# --------------------------------------------------------------------------- #

def init_storage():
    """Создание таблиц в БД (идемпотентно, в порядке внешних ключей)."""
    with db_engine_holder.get_engine().begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(hashtext('ai_hakaton_storage_schema'))"))
        for repo in ORDERED_REPOS:
            repo.create_table(connection)
        system_setting_repo.add_defaults(connection, TICKET_OPTION_DEFAULTS)
    logger.info('Storage schema is ready.')

def init_clients():
    """Подключение внешних клиентов.

    Postgres обязателен: соединение создаётся при импорте модуля, схема — в init_storage.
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
    device_client.on_startup_initialization()

def init_services():
    """Инициализация сервисов бизнес-логики.

    Схема БД и клиенты к этому моменту уже прошли свой старт.
    """
    data_service.on_startup_initialization()
    ai_agent_service.on_startup_initialization()
    auth_service.on_startup_initialization()
    device_service.on_startup_initialization()
    if hesk_delivery_service is not None:
        hesk_delivery_service.on_startup_initialization()
    logger.info('Domain services are ready.')

def init_components():
    """Инициализация компонент ядра: обработка ошибок и регистрация роутеров.

    Импорт роутеров — только внутри этой функции. Роутер зависит от провайдеров
    этого модуля, импорт на уровне файла создаёт цикл.
    """
    from fastapi.middleware.cors import CORSMiddleware

    from src.api.auth_router import auth_router
    from src.api.chat_router import chat_router
    from src.api.computer_router import computer_router
    from src.api.errors import register_exception_handlers
    from src.api.form_router import form_router
    from src.api.ticket_router import ticket_router

    register_exception_handlers(fastapi_component)

    fastapi_component.add_middleware(
        CORSMiddleware,
        allow_origins      = env_config.api_cors_origins,
        allow_credentials  = True,
        allow_methods      = ['GET', 'POST', 'DELETE'],
        allow_headers      = ['Content-Type'],
    )

    fastapi_component.on_startup_initialization(
        routers_list = [auth_router, ticket_router, form_router, computer_router, chat_router]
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

def get_auth_service() -> AuthService:
    return auth_service

def get_device_service() -> DeviceService:
    return device_service
