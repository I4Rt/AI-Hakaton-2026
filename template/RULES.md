# Правила добавления кода

Инструкция для разработчика и ИИ-агента. Заготовка в `backend/` намеренно без предметных таблиц, сервисов и роутеров. Новый код кладётся в существующие слои и подключается в `src/depends.py`. Каркас запуска, клиенты и протоколы уже собраны.

Перед правкой прочитай `_info.md` пакета, в который добавляется файл.

## Философия

Приложение слоистое. Данные идут в одну сторону:

`роутер → сервис → (клиент | репозиторий) → внешняя система | PostgreSQL`

Роутер не знает про БД, S3, Redis и Kafka. Клиент не знает предметных правил. Репозиторий читает и пишет одну таблицу и не вызывает другие сервисы. Вся предметная логика — в сервисе: проверки, ветвления, порядок вызовов, компенсация при сбое.

Сервис собирается композицией. Клиенты и репозитории приходят в конструктор из `depends.py`. Наследование для бизнес-логики не используется. Общий контракт слоя — `Protocol` с вложенными исключениями:

| Слой | Протокол | Файл |
| --- | --- | --- |
| Клиент | `ClientProtocol` | `src/clients/client_protocol.py` |
| Репозиторий | `RepoProtocol` | `src/db/repos/repo_protocol.py` |
| Сервис | `ServiceProtocol` | `src/services/service_protocol.py` |
| Компонент ядра | `ComponentProtocol` | `src/app_core/app_components/cmp_protocol.py` |
| Приложение | `SystemStateBaseAppProtocol` | `src/app_core/app_protocol.py` |

Стек синхронный: `psycopg2`, `boto3`, синхронный Redis, Kafka-клиент с внутренним asyncio-потоком. FastAPI при этом работает под uvicorn. Новый код остаётся синхронным. Переход на `asyncpg` и асинхронные репозитории — отдельная задача, её не начинают попутно.

Конфигурация читается один раз в `src/env_container.py` (`pydantic-settings`, файл `.env`). В остальных модулях берут `env_config`, а не `os.environ`.

Ответы API, включая ошибки, имеют форму `BaseResponseDTO`: `route`, `success`, `context`.

## Куда класть файл

```
backend/
├── main.py                         # init() + start_app(), без логики
├── requirements.txt
├── RULES.md
└── src/
    ├── app.py                      # сборка SystemStateBaseApp
    ├── depends.py                  # синглтоны, хронология старта, провайдеры
    ├── env_container.py
    ├── app_core/                   # жизненный цикл; без предметной задачи не менять
    │   └── app_components/
    ├── api/                        # роутеры, errors.py, позже auth.py
    ├── services/                   # вся бизнес-логика, один файл на зону
    ├── clients/                    # внешние системы
    ├── db/
    │   ├── db_client.py
    │   ├── models/                 # одна ORM-модель на файл
    │   └── repos/                  # один репозиторий на модель
    ├── dto/                        # контракты Pydantic
    └── tools/                      # enum и чистые функции
```

Имена файлов и классов:

| Что | Файл | Класс / переменная |
| --- | --- | --- |
| Модель | `db/models/note_model.py` | `NoteModel`, `__tablename__ = 'note_model'` |
| Репозиторий | `db/repos/note_repo.py` | `NoteRepo(BaseRepo)`, `_model = NoteModel` |
| DTO зоны | `dto/note_dto.py` | `NoteCreateDTO`, `NoteDTO`, `NoteResponseDTO` |
| Сервис данных | `services/data_service.py` | `DataService` |
| Сервис ИИ | `services/ai_service.py` | `AiService` (или имя по задаче: `summary_service.py`) |
| Другая зона | `services/mail_service.py` | свой класс, свой файл |
| Роутер | `api/note_router.py` | `note_router = APIRouter(...)` |
| Enum | `tools/note_status.py` | `class NoteStatus(str, Enum)` |
| Клиент новой системы | `clients/example_client.py` | реализует `ClientProtocol` |

Один файл — одна ответственность. Метод, который зовёт модель, в `DataService` не появляется. Метод, который только читает и пишет таблицы, в сервисе ИИ не появляется.

## Разделение сервисов

`DataService` ведёт данные: создать, прочитать, изменить, удалить, проверить владельца, проверить, что вложенный id принадлежит родителю из URL. Он комбинирует репозитории и клиенты хранилища.

Сервис ИИ — отдельный класс и отдельный файл. В нём промпт, вызов модели, разбор ответа, повтор и таймаут. Запись результата он делает через метод `DataService` (сервис ИИ получает `DataService` в конструкторе) либо через репозиторий своей зоны, если эта запись — часть той же зоны. Проверка владения при этом остаётся в сервисе, который открывает доступ к записи, и в роутер не переносится.

Почта, биллинг, оркестрация очереди и любая следующая зона — снова свой файл. В `DataService` для них оставляют только операции с данными, которые эта зона вызывает.

На каждый эндпоинт — один метод того сервиса, которому принадлежит операция. Роутер ИИ зависит от `get_ai_service`. Роутер данных зависит от `get_data_service`.

Исключения репозитория и клиента сервис переводит в исключения `ServiceProtocol` (`NotFoundException`, `AlreadyExistsException`, `AccessDeniedException`, `ValidationException`, `StorageException`, `AuthenticationException`, `PaymentRequiredException`). Роутер эти исключения не ловит: их в HTTP переводит `src/api/errors.py`.

| Исключение сервиса | HTTP |
| --- | --- |
| `AuthenticationException` | 401 |
| `PaymentRequiredException` | 402 |
| `AccessDeniedException` | 403 |
| `NotFoundException` | 404 |
| `AlreadyExistsException` | 409 |
| `ValidationException` | 422 |
| `StorageException` | 502 |
| прочий `ServiceException` | 500 |

Чужой ресурс — 403. Ресурс не найден или вложенность URL не сходится (дочерняя сущность не принадлежит родителю из пути) — 404. Новый тип исключения, которому нужен свой код, добавляется вложенным классом в `ServiceProtocol` и строкой в `SERVICE_EXCEPTION_STATUS`.

## Компоненты ядра

Файлы `src/app_core/` не меняют, пока задача не требует нового движка на всё приложение:

- `system_state_app.py` — uvicorn и фоновые компоненты в одном цикле;
- `fastapi_cmp.py` — регистрация списка роутеров;
- `consumer_cmp.py` — цикл очереди: пауза, backoff, остановка;
- `app_protocol.py`, `cmp_protocol.py`.

Новый роутер передаётся списком в `init_components()`. Новая очередь передаётся единицей работы в конструктор `QueueConsumerComponent` в `depends.py`. Единица — функция без аргументов, возвращает `bool`: `True` (обработано, читать дальше), `False` (очередь пуста), исключение (backoff). Сама функция живёт в сервисе. Цикл в `consumer_cmp.py` под задачу не переписывают.

Обработчики ошибок FastAPI остаются в `src/api/errors.py` и подключаются из `init_components`. В роутерах повторяющихся `try/except` нет.

`API_RELOAD` оркестратор не применяет. Точка входа — `python main.py`.

## Как провести одну задачу

1. Поле окружения, если появилась новая настройка: `Field(alias='ENV_NAME', default=...)` в `EnvConfig`. Секреты — в `.env`, в коде только безопасный default.
2. Enum или чистая функция — в `src/tools/`, если значение не тянет за собой клиент и репозиторий.
3. ORM-модель в `src/db/models/`. Репозиторий в `src/db/repos/`, наследник `BaseRepo`.
4. Экземпляр репозитория в `depends.py` и в `ORDERED_REPOS`. Родительская таблица раньше таблицы, которая на неё ссылается.
5. DTO запроса и ответа в `src/dto/`. Ответ наследуется от `BaseResponseDTO`.
6. Метод в сервисе нужной зоны. Сервис создаётся в блоке 2 `depends.py`, `on_startup_initialization()` вызывается из `init_services()`.
7. Провайдер `get_<name>_service()` в блоке 4.
8. Роутер в `src/api/`. Импорт роутера — внутри `init_components()`, затем имя добавляется в `routers_list`.
9. Если операция читает очередь в фоне — метод сервиса регистрируется в `units` у `QueueConsumerComponent`.

Схема БД создаётся на старте: `BaseRepo.create_table()` создаёт отсутствующую таблицу и добавляет отсутствующие колонки. Типы колонок, переименования и удаления сами не применяются. Alembic не подключают. У новой колонки на непустой таблице нужен `server_default`, иначе `ADD COLUMN` на заполненной таблице не пройдёт. `default=` в ORM не меняет `DEFAULT` уже существующей колонки.

Сессия — транзакция: `DBSessionMaker.get_session()` делает commit на успешном выходе и rollback при исключении. DTO из ORM собирают внутри сессии (`Model.model_validate`), после закрытия объект отсоединён. Наружу из репозитория уходит DTO, не ORM-объект.

Модель:

```python
class NoteModel(BaseModel):
    __tablename__ = 'note_model'

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # ForeignKey(..., ondelete='CASCADE'), индекс на внешний ключ
    # Enum: SAEnum(Status, name='note_status', values_callable=lambda e: [i.value for i in e])
```

Репозиторий ловит `IntegrityError` и поднимает `EntityAlreadyExistsException`. Отсутствие строки — `EntityNotFoundException`. Оба класса лежат на `RepoProtocol`.

## Правила API

Префикса версии (`/vN`) нет, пока его явно не попросили.

URL повторяет иерархию данных. Дочерний роутер вкладывается в родительский:

```python
note_router = APIRouter(
    prefix = '/note',
    tags   = ['Заметки']
)

@note_router.post(
    '',
    response_model = NoteResponseDTO,
    status_code    = status.HTTP_201_CREATED
)
def create_note(
    note_dto:     NoteCreateDTO,
    data_service: DataService = Depends(get_data_service)
):
    note = data_service.create_note(note_dto)
    return NoteResponseDTO(route='/note', success=True, note=note)

note_router.include_router(comment_router, prefix='/{note_id}')
```

Именование пути:

- сегмент — существительное в нижнем регистре: `/note`, `/note/{note_id}/comment`;
- глагол выражает метод HTTP, а не хвост пути: создание — `POST` коллекции и статус 201, список — `GET` коллекции, одна запись — `GET /{id}`, частичное изменение — `PATCH /{id}`, полная замена — `PUT /{id}`, удаление — `DELETE /{id}`;
- параметр пути — `{entity_id}`;
- действие, которое не является CRUD, — отдельный сегмент на коллекции или на записи: `/note/{note_id}/summary`, `/user/register`;
- вызовы другой службы, не пользовательский ресурс, живут под префиксом `/service` и в своём роутере;
- тег Swagger задаётся только на роутере верхнего уровня, по-русски, и описывает всю вложенную зону. У вложенного роутера тега нет, иначе операция задваивается;
- поле `route` в DTO — шаблон пути (`'/note/{note_id}'`), а не URL с подставленным id.

Роутер делает три вещи: принять и провалидировать тело силами Pydantic, вызвать один метод сервиса, вернуть DTO. Проверка владельца ходит в БД, поэтому она в сервисе.

Зависимости доступа, когда они появятся, лежат в `src/api/auth.py` и подключаются через `Depends`, а не копируются в каждый обработчик. В примере это HTTP Basic: `get_current_user` и `require_role(...)`. Пароль хранится хэшем. Хэш и проверка — `src/tools/security.py` (`bcrypt` напрямую, пароль обрезается до 72 байт). `passlib` не используют.

Исключение аутентификации, которому нужен заголовок `WWW-Authenticate`, переводится в `HTTPException` внутри зависимости `auth.py`. Остальные ошибки из роутера не перехватывают.

Эндпоинт ИИ выглядит так же, но зависит от своего сервиса:

```python
@note_router.post(
    '/{note_id}/summary',
    response_model = NoteSummaryResponseDTO
)
def summarize_note(
    note_id:    UUID,
    ai_service: AiService = Depends(get_ai_service)
):
    summary = ai_service.summarize_note(note_id)
    return NoteSummaryResponseDTO(
        route   = '/note/{note_id}/summary',
        success = True,
        summary = summary
    )
```

`summarize_note` сам берёт запись через `DataService` и вызывает модель. В роутере этого нет.

Импорт роутера внутри `init_components` обязателен: роутер импортирует провайдер из `depends.py`, импорт на уровне модуля замыкает цикл.

## Оформление текстов

- Имена в коде — английские: модули и функции `snake_case`, классы `PascalCase`, константы `UPPER_SNAKE`.
- Комментарий и docstring — по-русски, коротко, про назначение и ограничение. Комментарий, который повторяет имя функции, не пишут.
- Текст исключения, поле `context` ответа и сообщения `loguru` — по-английски, с сущностью и идентификатором: `Note {note_id} not found`.
- Теги Swagger — по-русски.
- Логгер — `loguru`. Успешное изменение — `logger.info`, необязательная внешняя система недоступна — `logger.warning`, сбой операции — `logger.error`. `print` остаётся в разборе `.env` и в остановке оркестратора.
- В тексте для человека нет эмодзи.
- Именованные аргументы в новом коде выравнивают так же, как соседние вызовы в том же файле.

## Пакеты и готовые инструменты

Новый пакет в `requirements.txt` не добавляют, пока задача не перестаёт решаться уже подключёнными библиотеками. Привычный набор:

| Задача | Чем пользоваться |
| --- | --- |
| HTTP API | FastAPI, `APIRouter`, `Depends`, `status` |
| DTO и настройки | Pydantic 2, `pydantic-settings` |
| БД | SQLAlchemy 2, драйвер `psycopg2` (`postgresql://`) |
| Логи | `loguru` |
| Пароли | `bcrypt` через `src/tools/security.py` |
| Объекты | `VersityGWClient` (boto3, path-style, SigV4) |
| Кэш, TTL, дедуп | `RedisClient` |
| Очередь | `KafkaClient` |
| Локальный ключ-значение | `DiskcacheClient` |
| Почта | `SMTPClient`, когда задача про почту |
| Загрузка файла | `python-multipart` уже есть |
| WebSocket | штатный WebSocket FastAPI; пакет `websockets` уже стоит для uvicorn |

Не подключать попутно: Alembic, `passlib`, `asyncpg`, httpx, aiohttp, новую ORM, новый логгер.

Клиенты уже реализуют нужные операции. Повторять их через `boto3`, `redis` или `aiokafka` из сервиса не нужно.

`VersityGWClient`: `ensure_bucket`, `upload_bytes`, `upload_file`, `upload_fileobj`, `download_bytes`, `download_file`, `delete_object`, `delete_prefix`, `object_exists`, `stat_object`, `list_objects`, `get_posix_path`, `get_https_url`, `get_presigned_put_url`, `get_public_url`, `get_file_links`, `resolve_object`. Ошибки клиента — `UploadException`, `DownloadException`, `ObjectNotFoundException`, `BucketNotFoundException`.

`RedisClient` (публичные методы): `set_expiring(key, value, ttl_seconds)`, `get(key)`, `take(key)` (атомарный GETDEL), `remove(key)`, `register_processed(key, ttl_seconds)` (`True` — ключ новый). Приватные `__set_value` / `__get` не вызывать: `__get` ссылается на исключение, которого у класса нет.

`KafkaClient`: `create_topic` (повтор — `TopicAlreadyCreatedException`), `create_message`, `consume_message(topic, group_id)` для потока с группой. Пустая очередь — `TopicEmptyException`. `read_message` offset группы не двигает, для демона его не берут. Тело сообщения — строка или bytes; сериализация DTO (`model_dump_json` / `model_validate_json`) делается в сервисе.

`DiskcacheClient`: `put(key, value)`, `get(key)`. Отсутствие ключа приходит исключением хранилища, его обрабатывает сервис.

`SMTPClient.send_mail(MailBodyDTO)` доступен как файл, но в `depends.py` не создаётся. Модуль импортирует `requests`, а этого пакета в `requirements.txt` нет. Подключать клиент вместе с зависимостью и только когда появляется задача на почту. До этого `smtp_client` не импортируют из `depends.py`, иначе приложение не стартует.

Недоступность S3, Redis и Kafka на старте логируется и приложение не останавливает. Postgres и diskcache для старта нужны. Если конкретной задаче Redis или Kafka обязательны, сервис сообщает об этом своим исключением в момент вызова, а не сменой общей политики старта.

## Что не делать в заготовке

- Не копировать предметную модель примера (пользователи платформы, проекты, датасеты, обучение), пока задача этого не требует.
- Не класть бизнес-логику в роутер, репозиторий, клиент, `tools` или `app_core`.
- Не дописывать вызов ИИ, почту или очередь методами внутрь `DataService`.
- Не править `app_core` ради одной фичи.
- Не заводить `/vN` и Alembic по собственной инициативе.
- Не создавать сервис внутри обработчика запроса. Сервисы — синглтоны из `depends.py`.
