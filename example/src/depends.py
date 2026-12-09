"""DI-контейнер приложения.

Порядок содержимого:
1. компоненты нижнего уровня — подключения, клиенты, репозитории, компоненты ядра;
2. сервисы — собираются композицией из объектов шага 1;
3. функции инициализации — задают хронологию старта:
   схема БД → подключения клиентов → сервисы → компоненты;
4. провайдеры (`get_*`) — отдают зависимости в роутеры через `Depends`.

Итоговые init-функции передаются в `app.py`, где попадают в основной класс приложения.
"""

from .env_container import env_config

from src.app_core.app_components.fastapi_cmp import FastApiComponent
from src.app_core.app_components.consumer_cmp import QueueConsumerComponent

from src.clients.versitygw_client import VersityGWClient
from src.clients.redis_client import RedisClient
from src.clients.kafka_client import KafkaClient
from src.clients.diskcache_client import DiskcacheClient
from src.clients.smtp_client import SMTPClient

from src.db.db_client import DBEngineHolder, DBSessionMaker
from src.db.repos.user_repo import UserRepo
from src.db.repos.project_repo import ProjectRepo
from src.db.repos.project_label_repo import ProjectLabelRepo
from src.db.repos.dataset_repo import DatasetRepo
from src.db.repos.s3_file_repo import S3FileRepo
from src.db.repos.markup_repo import MarkupRepo
from src.db.repos.detection_model_repo import DetectionModelRepo
from src.db.repos.conversion_repo import ConversionRepo

from src.services.diskcache_service import DiskcacheService
from src.services.data_service import DataService
from src.services.training_service import TrainingService
from src.services.conversion_service import ConversionService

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

user_repo            = UserRepo(db_session_maker, db_engine_holder)
project_repo         = ProjectRepo(db_session_maker, db_engine_holder)
project_label_repo   = ProjectLabelRepo(db_session_maker, db_engine_holder)
dataset_repo         = DatasetRepo(db_session_maker, db_engine_holder)
s3_file_repo         = S3FileRepo(db_session_maker, db_engine_holder)
markup_repo          = MarkupRepo(db_session_maker, db_engine_holder)
detection_model_repo = DetectionModelRepo(db_session_maker, db_engine_holder)
conversion_repo =      ConversionRepo(db_session_maker, db_engine_holder)

# Таблицы создаются в порядке зависимостей внешних ключей
ORDERED_REPOS = (
    user_repo,
    project_repo,
    project_label_repo,
    dataset_repo,
    s3_file_repo,
    markup_repo,
    detection_model_repo, # модели = задачи обучения: FK на user/dataset/s3_file выше
    conversion_repo,      # квантование: FK на user/detection_model/s3_file выше
)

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
    client_id = env_config.kafka_client_id,
    username = env_config.kafka_username,
    password = env_config.kafka_password,
    security_protocol = env_config.kafka_security_protocol,
    sasl_mechanism = env_config.kafka_sasl_mechanism,
)

diskcache_client = DiskcacheClient(
    working_dir = env_config.diskcache_dir
)

fastapi_component = FastApiComponent(
    title = env_config.api_name
)

smtp_client = SMTPClient(
    server_host=env_config.smtp_host,
    server_port=env_config.smtp_port,
    mail_route=env_config.smtp_mail_route,
    sec_key=env_config.smtp_token,
)

# --------------------------------------------------------------------------- #
# 2. Сервисы                                                                   #
# --------------------------------------------------------------------------- #

diskcache_service = DiskcacheService(
    diskcache_client = diskcache_client
)

data_service = DataService(
    s3_client          = s3_client,
    s3_bucket          = env_config.s3_default_bucket,
    s3_models_bucket   = env_config.s3_models_bucket,
    diskcache_service  = diskcache_service,
    redis_client       = redis_client,
    smtp_client        = smtp_client,
    user_repo          = user_repo,
    project_repo       = project_repo,
    project_label_repo = project_label_repo,
    dataset_repo       = dataset_repo,
    s3_file_repo       = s3_file_repo,
    markup_repo        = markup_repo,
    
    email_code_expire_timeout = env_config.email_code_expire_timeout
)

training_service = TrainingService(
    kafka_client          = kafka_client,
    redis_client          = redis_client,
    s3_client             = s3_client,
    detection_model_repo  = detection_model_repo,
    markup_repo           = markup_repo,
    user_repo             = user_repo,
    project_repo          = project_repo,
    dataset_repo          = dataset_repo,
    s3_file_repo          = s3_file_repo,
    data_service          = data_service,
    posix_root            = env_config.s3_posix_root,
    tasks_topic           = env_config.kafka_tasks_topic,
    feedback_topic        = env_config.kafka_feedback_topic,
    feedback_group        = env_config.kafka_feedback_group,
    processed_ttl_sec     = env_config.processed_message_ttl_sec,
    link_ttl_sec          = env_config.s3_link_ttl_sec,
)

conversion_service = ConversionService(
    kafka_client                = kafka_client,
    s3_client                   = s3_client,
    model_repo                  = detection_model_repo,
    conversion_repo             = conversion_repo,
    conversation_topic          = env_config.kafka_conversation_tasks_topic,
    conversation_feedback_topic = env_config.kafka_conversation_feedback_topic,
)

# --------------------------------------------------------------------------- #
# Фоновый демон-потребитель обратной очереди (обучение)                        #
# Единица работы = одна итерация чтения+обработки; цикл владеет компонентом.    #
# --------------------------------------------------------------------------- #

queue_consumer_component = QueueConsumerComponent(
    units=[
        ('training-feedback', training_service.consume_feedback_once),
    ]
)

# --------------------------------------------------------------------------- #
# 3. Хронология инициализации                                                  #
# --------------------------------------------------------------------------- #

def init_storage():
    """Создание таблиц в БД (идемпотентно)."""
    for repo in ORDERED_REPOS:
        repo.create_table()
    logger.info('Storage schema is ready.')

def init_clients():
    """Подключение внешних клиентов."""
    s3_client.on_startup_initialization()
    # Бакет изображений создаёт бэкенд; бакет моделей — сервис обучения
    # (он пишет в него напрямую через POSIX-диск VersityGW).
    try:
        s3_client.ensure_bucket(env_config.s3_default_bucket)
    except Exception as e:
        logger.warning(f'VersityGW bucket "{env_config.s3_default_bucket}" not ensured: {e}')
    logger.info('VersityGW client is ready.')

    # Redis в контуре «пользователи + датасеты» не обязателен: недоступность
    # хранилища не должна блокировать запуск приложения.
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

    # Без мультипликаторов стоимость обучения не рассчитать — запуск прерывается.
    diskcache_client.on_startup_initialization()
    logger.info('Diskcache client is ready.')

    try:
        smtp_client.on_startup_initialization()
        logger.info('SMTP client is ready.')
    except Exception as e:
        logger.warning(f'SMTP is unavailable, continuing without SMTP: {e}')

def init_services():
    """Инициализация сервисов бизнес-логики."""
    # Мультипликаторы стоимости обучения: создаются из пресета, если их ещё нет.
    diskcache_service.on_startup_initialization()
    data_service.on_startup_initialization()
    # Идемпотентно создаёт очереди training-tasks / training-feedback.
    training_service.on_startup_initialization()
    conversion_service.on_startup_initialization()

def init_components():
    """Инициализация компонент ядра: обработка ошибок и регистрация роутеров.

    Импорт роутеров отложенный: роутеры сами зависят от провайдеров этого модуля.
    """
    from src.api.errors import register_exception_handlers
    from src.api.settings_router import settings_router
    from src.api.user_router import user_router
    from src.api.project_router import project_router
    from src.api.s3_router import file_router
    from src.api.service_router import service_router
    from src.api.status_ws_router import status_ws_router
    from src.api.deploy_router import deploy_router

    register_exception_handlers(fastapi_component)

    # CORS: полностью открыт (все источники/методы/заголовки) + credentials.
    # allow_origin_regex='.*' эхо-отражает Origin (совместимо с credentials).
    from fastapi.middleware.cors import CORSMiddleware
    fastapi_component.add_middleware(
        CORSMiddleware,
        allow_origin_regex='.*',
        allow_credentials=True,
        allow_methods=['*'],
        allow_headers=['*'],
        expose_headers=['*'],
        max_age=86400,
    )
    logger.info('CORS enabled: fully open (all origins/methods/headers, credentials allowed).')

    fastapi_component.on_startup_initialization(
        routers_list=[
            user_router,
            project_router,
            file_router,
            service_router,
            status_ws_router,
            deploy_router,
            settings_router,
        ]
    )

    # Демон обратной очереди сконфигурирован здесь, но запускается оркестратором
    # приложения (SystemStateBaseApp) наряду с uvicorn — см. app.py / main.py.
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
# --------------------------------------------------------------------------- #

def get_data_service() -> DataService:
    # to provide data service to routers
    return data_service

def get_training_service() -> TrainingService:
    # to provide training service to routers
    return training_service

def get_conversion_service() -> ConversionService:
    # to provide conversion service to routers
    return conversion_service
