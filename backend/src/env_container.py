from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic_core import ValidationError
from pydantic import Field, SecretStr
import sys, json

class EnvConfig(BaseSettings):

    model_config = SettingsConfigDict(
        env_file          = '.env',
        env_file_encoding = 'utf-8',
        extra             = 'allow'
    )

    db_host:str  = Field(alias='DB_HOST',  default='localhost')
    db_port:int  = Field(alias='DB_PORT',  default=5432      )
    db_user:str  = Field(alias='DB_USER',  default='postgres' )
    db_pass:str  = Field(alias='DB_PASS',  default='qwerty'   )
    db_name:str  = Field(alias='DB_NAME',  default='app'      )

    api_host:str = Field(alias='API_HOST', default='0.0.0.0'  )
    api_port:int = Field(alias='API_PORT', default=8000       )
    api_name:str = Field(alias='API_NAME', default='api'      )
    api_cors_origins: list[str] = Field(alias='API_CORS_ORIGINS', default_factory=list)

    jwt_secret: SecretStr | None = Field(alias='JWT_SECRET', default=None, min_length=32)
    jwt_ttl_seconds: int = Field(alias='JWT_TTL_SECONDS', default=3600, gt=0)
    jwt_cookie_secure: bool = Field(alias='JWT_COOKIE_SECURE', default=False)

    # Оркестратор запускает uvicorn программно, флаг reload не применяется.
    api_reload:bool = Field(alias='API_RELOAD', default=False)

    # VersityGW (S3-шлюз поверх POSIX). Имена полей совпадают с VersityGWClient.
    s3_endpoint_url:str        = Field(alias='S3_ENDPOINT_URL',        default='http://127.0.0.1:7070')
    s3_public_endpoint_url:str = Field(alias='S3_PUBLIC_ENDPOINT_URL', default=''                     )
    s3_access_key:str          = Field(alias='S3_ACCESS_KEY',          default='changeme'             )
    s3_secret_key:str          = Field(alias='S3_SECRET_KEY',          default='changeme'             )
    s3_region:str              = Field(alias='S3_REGION',              default='us-east-1'            )
    s3_posix_root:str          = Field(alias='S3_POSIX_ROOT',          default='./data'               )
    s3_default_bucket:str      = Field(alias='S3_DEFAULT_BUCKET',      default='app-data'             )

    redis_host:str          = Field(alias='REDIS_HOST',     default='localhost')
    redis_port:int          = Field(alias='REDIS_PORT',     default=6379       )
    redis_db:int            = Field(alias='REDIS_DB',       default=0          )
    redis_password:str|None = Field(alias='REDIS_PASSWORD', default=None       )

    kafka_bootstrap_servers:str = Field(alias='KAFKA_BOOTSTRAP_SERVERS', default='localhost:9092')
    kafka_username:str          = Field(alias='KAFKA_USERNAME',          default='app'           )
    kafka_password:str          = Field(alias='KAFKA_PASSWORD',          default='changeme'      )
    kafka_security_protocol:str = Field(alias='KAFKA_SECURITY_PROTOCOL', default='SASL_PLAINTEXT')
    kafka_sasl_mechanism:str    = Field(alias='KAFKA_SASL_MECHANISM',    default='PLAIN'         )
    kafka_client_id:str         = Field(alias='KAFKA_CLIENT_ID',         default='app-kafka-client')

    # Поля клиента почты. Сам SMTPClient в depends не создаётся, пока нет задачи на почту.
    smtp_host:str       = Field(alias='SMTP_HOST',       default='http://127.0.0.1')
    smtp_port:int       = Field(alias='SMTP_PORT',       default=80                )
    smtp_mail_route:str = Field(alias='SMTP_MAIL_ROUTE', default='/noreply/mail'   )
    smtp_token:str      = Field(alias='SMTP_TOKEN',      default=''                )

    # Ollama. На старте необязателен: недоступность пишется в лог и не останавливает приложение.
    # Адрес и модель задаются окружением. Адрес удалённого сервера прототипа сюда не подставляется.
    ollama_base_url:str        = Field(alias='OLLAMA_BASE_URL',        default='http://127.0.0.1:11434')
    ollama_api_key:str         = Field(alias='OLLAMA_API_KEY',         default=''                      )
    ollama_model:str           = Field(alias='OLLAMA_MODEL',           default='llama3.2'              )
    ollama_timeout_seconds:int = Field(alias='OLLAMA_TIMEOUT_SECONDS', default=60                      )
    ollama_probe_timeout_seconds:float = Field(alias='OLLAMA_PROBE_TIMEOUT_SECONDS', default=5.0, gt=0)
    ollama_temperature:float   = Field(alias='OLLAMA_TEMPERATURE',     default=0.0                     )
    ollama_num_ctx:int         = Field(alias='OLLAMA_NUM_CTX',          default=4096, gt=0              )
    ollama_num_predict:int     = Field(alias='OLLAMA_NUM_PREDICT',      default=512, gt=0               )
    ollama_keep_alive:str      = Field(alias='OLLAMA_KEEP_ALIVE',       default='30m'                   )
    ollama_think:bool          = Field(alias='OLLAMA_THINK',            default=False                   )
    ollama_max_concurrent:int  = Field(alias='OLLAMA_MAX_CONCURRENT',   default=2, gt=0                 )

    # Диалог заполнения заявки. История в этих полях не хранится.
    ai_max_retries:int = Field(alias='AI_MAX_RETRIES', default=2, ge=0)
    ai_max_stagnation_iterations:int = Field(alias='AI_MAX_STAGNATION_ITERATIONS', default=3, gt=0)
    ai_max_classification_iterations:int = Field(alias='AI_MAX_CLASSIFICATION_ITERATIONS', default=15, gt=0)
    ai_max_field_iterations:int = Field(alias='AI_MAX_FIELD_ITERATIONS', default=15, gt=0)
    ai_debug:bool = Field(alias='AI_DEBUG', default=True)

    # Транспорт WebSocket-диалога.
    chat_max_message_chars:int = Field(alias='CHAT_MAX_MESSAGE_CHARS', default=8000, gt=0)
    chat_idle_timeout_seconds:float = Field(alias='CHAT_IDLE_TIMEOUT_SECONDS', default=600.0, gt=0)

    hesk_bridge_url: str = Field(alias='HESK_BRIDGE_URL', default='')
    hesk_bridge_token: SecretStr = Field(alias='HESK_BRIDGE_TOKEN', default=SecretStr(''))
    hesk_timeout_seconds: float = Field(alias='HESK_TIMEOUT_SECONDS', default=10, gt=0, le=60)

    diskcache_dir:str = Field(alias='DISKCACHE_DIR', default='./cache')

try:
    env_config = EnvConfig()
except ValidationError as e:
    e_json = json.loads(e.json(include_input=False))
    for message in e_json:
        print('Error of .env file config:')
        print(f'\t Field: {message["loc"][0]}')
        print(f'\t Msg: {message["msg"]}')
    sys.exit(1)

__all__ = ['env_config']
