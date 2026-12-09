from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic_core import ValidationError
from pydantic import Field
import time, sys, json

class EnvConfig(BaseSettings):

    model_config = SettingsConfigDict(
        env_file='.env',
        env_file_encoding='utf-8',
        extra='allow'
    )

    db_host:str  = Field(alias='DB_HOST',  default='localhost'  )
    db_port:int  = Field(alias='DB_PORT',  default=5432         )
    db_user:str  = Field(alias='DB_USER',  default='postgres'   )
    db_pass:str  = Field(alias='DB_PASS',  default='qwerty'     )
    db_name:str  = Field(alias='DB_NAME',  default='stp-backend')

    api_host:str = Field(alias='API_HOST', default='0.0.0.0'    )
    api_port:int = Field(alias='API_PORT', default=8000         )
    api_name:str = Field(alias='API_NAME', default='stp-main'   )

    api_reload:bool = Field(alias='API_RELOAD', default=False)

    # VersityGW (S3-шлюз поверх POSIX). Поля соответствуют параметрам VersityGWClient
    # и совпадают по именам с настройками сервиса обучения (stp-trainer).
    # TODO: перед публикацией репозитория вынести ключи в .env / секрет-хранилище.
    s3_endpoint_url:str        = Field(alias='S3_ENDPOINT_URL',        default='http://127.0.0.1:7070')
    # Внешний (HTTPS) адрес для ссылок наружу; пусто -> берётся s3_endpoint_url.
    s3_public_endpoint_url:str = Field(alias='S3_PUBLIC_ENDPOINT_URL', default=''                     )
    s3_access_key:str          = Field(alias='S3_ACCESS_KEY',          default='stpadmin'             )
    s3_secret_key:str          = Field(alias='S3_SECRET_KEY',          default='stpadminsecret'       )
    s3_region:str              = Field(alias='S3_REGION',              default='us-east-1'            )
    # Корень POSIX-бэкенда VersityGW, видимый с этого узла: {s3_posix_root}/{bucket}/{key}.
    s3_posix_root:str          = Field(alias='S3_POSIX_ROOT',          default='./deploy/versitygw/data')
    # Бакет изображений датасетов и аватаров (его же читает сервис обучения).
    s3_default_bucket:str      = Field(alias='S3_DEFAULT_BUCKET',      default='stp-datasets'         )
    # Бакет результатов обучения — его наполняет сервис обучения ({task_id}/run/...).
    s3_models_bucket:str       = Field(alias='S3_MODELS_BUCKET',       default='stp-models'           )
    # Срок жизни presigned-ссылок на модели, которые отдаются пользователю (максимум SigV4 — 7 суток).
    s3_link_ttl_sec:int        = Field(alias='S3_LINK_TTL_SEC',        default=3600                   )

    # Redis: в контуре «пользователи + датасеты» не обязателен, подключение опционально.
    redis_host:str          = Field(alias='REDIS_HOST',     default='localhost')
    redis_port:int          = Field(alias='REDIS_PORT',     default=6379       )
    redis_db:int            = Field(alias='REDIS_DB',       default=0          )
    redis_password:str|None = Field(alias='REDIS_PASSWORD', default=None       )

    kafka_bootstrap_servers:str = Field(
        alias='KAFKA_BOOTSTRAP_SERVERS',
        default='localhost:9092'
    )
    kafka_host:str = Field(alias='KAFKA_HOST', default='localhost')
    kafka_port:int = Field(alias='KAFKA_PORT', default=9092)
    kafka_username:str = Field(alias='KAFKA_USERNAME', default='stp')
    kafka_password:str = Field(alias='KAFKA_PASSWORD', default='Xg11II0QKUyeTkLA1X0D1kA2')
    kafka_security_protocol:str = Field(alias='KAFKA_SECURITY_PROTOCOL', default='SASL_PLAINTEXT')
    kafka_sasl_mechanism:str = Field(alias='KAFKA_SASL_MECHANISM', default='PLAIN')
    kafka_client_id:str = Field(
        alias='KAFKA_CLIENT_ID',
        default='stp-backend-kafka-client'
    )

    # Интеграция обучения: имена очередей, группа консьюмера обратной очереди
    # и TTL записей о обработанных сообщениях в Redis (защита от дублей).
    kafka_tasks_topic:str    = Field(alias='KAFKA_TASKS_TOPIC',    default='training-tasks'        )
    kafka_feedback_topic:str = Field(alias='KAFKA_FEEDBACK_TOPIC', default='training-feedback'      )
    kafka_feedback_group:str = Field(alias='KAFKA_FEEDBACK_GROUP', default='stp-backend-feedback'   )

    kafka_conversation_tasks_topic:str    = Field(alias='KAFKA_CONVERSION_TASKS_TOPIC',    default='conversion-tasks'        )
    kafka_conversation_feedback_topic:str = Field(alias='KAFKA_CONVERSION_FEEDBACK_TOPIC', default='conversion-feedback'      )
    kafka_conversation_feedback_group:str = Field(alias='KAFKA_CONVERSION_FEEDBACK_GROUP', default='stp-backend-conversion-feedback'   )
    
    processed_message_ttl_sec:int = Field(alias='PROCESSED_MESSAGE_TTL_SEC', default=36000)  # 10 часов

    email_code_expire_timeout: int = Field(alias='EMAIL_CODE_EXPIRE_TIMEOUT', default = 5 * 60)

    smtp_host:       str = Field(alias='SMPT_HOST',       default = 'https://smtp.aes-lab.space'                                      )
    smtp_port:       int = Field(alias='SMPT_PORT',       default = 80                                                                )
    smtp_mail_route: str = Field(alias='SMTP_MAIL_ROUTE', default = '/noreply/mail'                                                   )
    smtp_token:      str = Field(alias='SMTP_TOKEN',      default = '74404844c1ed9a9b56bab2a44b99a35ab036aff360bf8869972240b92d2baca2')

    # Каталог diskcache с мультипликаторами расчёта стоимости обучения.
    diskcache_dir:str = Field(alias='DISKCACHE_DIR', default='./cache')

try:
    env_config = EnvConfig() 
except ValidationError as e:
    e_json = json.loads(e.json())
    for message in e_json:
        print('Error of .env file config:')
        print(f'\t Field: {message["loc"][0]}')
        print(f'\t Msg: {message["msg"]}, but specified {message["input"]}')
    sys.exit(1)

__all__ = ['env_config']
