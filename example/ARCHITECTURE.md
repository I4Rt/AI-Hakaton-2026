# stp-backend — Описание архитектуры системы

> Документ описывает принципы работы backend-части NoCode‑платформы обучения
> моделей компьютерного зрения (CV) для встраиваемого ИИ (EmbeddedAI).
> Составлен по текущему коду‑скелету (`src/`), комментариям `_info.md` и паспорту
> проекта «Встраиваемый бортовой комплекс систем компьютерного зрения».
>
> На текущем этапе закрыт контур **«пользователи + создание датасетов»**, и поверх
> него добавлен MVP контура **«обучение моделей + биллинг токенов»** (раздел 11):
> оркестрация через Kafka, поэтапные чекпоинты, HTTP‑шлюз доступности и оплата
> обучения целиком до запуска. Стоимость считается по мультипликаторам; если
> обучение не выполнилось, токены возвращаются. Квантование и экспорт моделей
> под NPU по‑прежнему не входят в реализацию.

---

## 0. Зафиксированные проектные решения

Решения, согласованные с автором структуры (действуют для текущего контура):

- **Аутентификация — HTTP Basic** (простая схема на старте); пароль хранится как
  хэш (`password_hash`), проверка — через зависимость FastAPI.
- **Авторизация — только владелец.** Пользователь работает лишь со своими
  проектами/датасетами. Шаринг проектов/датасетов — будущий этап и потребует
  механизма эффективного копирования (по аналогии с `Markup`/`S3FileStorage`).
- **Роли** — `UserRole` (`ADMINISTRATOR`, `CONSUMER`), уже используется в БД и DTO;
  проверки роли — через `Depends(require_role(...))`.
- **Хранилище — VersityGW (S3-шлюз поверх POSIX).** Единый универсальный
  `S3FileStorage`: и изображения, и обученные модели (`.pt`) хранятся одинаково;
  тип файла различается полем `content_type`. Каждый объект доступен и по S3
  (HTTPS-ссылка `s3_link`), и как файл на общем диске (`s3_posix`) — так сервис
  обучения читает датасеты и пишет модели без передачи файлов через сеть.
  Изображения лежат в `S3_DEFAULT_BUCKET`, модели — в `S3_MODELS_BUCKET`
  (`s3_bucket`).
- **Миграции — `create_table()` при старте**, без Alembic: создаёт отсутствующие
  таблицы и **добавляет новые колонки модели** в уже существующие. Типы,
  переименования и удаления колонок автоматически не применяются.
- **Версионирование API** (`/vN`) пока **не вводится** — до отдельной просьбы.
- **Разметка — фиксированная схема COCO**: это устоявшийся формат обмена между
  backend и frontend. Поле `labels_json` — `JSON/JSONB` (см. 6.3).
- **Конфигурация** — значения задаются дефолтами в `env_container` под поля
  соответствующих классов (S3, Redis, БД, API).
- **Разделение слоёв роутер/сервис** — на каждый API‑эндпоинт своя функция в
  `DataService`; в роутере остаются только валидации/проверки (см. 7.1).

Решения, принятые при реализации:

- **Хэширование паролей — `bcrypt` напрямую** (без `passlib`): `passlib` не
  поддерживается и несовместим с `bcrypt >= 4.1`. Ограничение bcrypt в 72 байта
  учтено в `src/tools/security.py` и в валидации DTO.
- **Драйвер БД — синхронный `psycopg2`** (`postgresql://...`), как и заложено в
  `db_client.py` и `requirements.txt`. Присланный `DATABASE_URL` с `asyncpg`
  разобран на поля `DB_HOST/DB_PORT/DB_USER/DB_PASS/DB_NAME`; переход на async
  потребует переписывания `db_client`, репозиториев и сервисов (отдельная задача).
- **Роль при публичной регистрации всегда `CONSUMER`.** `ADMINISTRATOR` заводится
  только скриптом `scripts/create_superuser.py`.
- **Почта при регистрации не верифицируется** (только длина) — проверка на
  втором этапе.
- **`labels_json` — `JSONB`** с `server_default` пустой разметки
  `{"annotations": []}`.
- **`DBSessionMaker.get_session()` — сессия‑транзакция**: commit при успешном
  выходе, rollback при исключении. Это даёт атомарность «в рамках одной
  транзакции» для будущего удаления `Markup` + `S3FileModel`.

Решения, принятые при реализации контура обучения (раздел 11):

- **Точка входа — через оркестратор.** `main.py` поднимает приложение через
  `SystemStateBaseApp.init()`/`start_app()` (не через uvicorn‑фабрику с reload,
  как было раньше): демону обратной очереди нужен процесс, живущий рядом с
  uvicorn в одном событийном цикле (`asyncio.gather`).
- **Обмен с сервисом обучения — событийный (Kafka), проверка доступности —
  синхронная (HTTP).** Задачи и поэтапные чекпоинты идут через Kafka (низкая
  частота, устойчивость к недоступности сторон); «можно ли продолжать» —
  через HTTP‑шлюз `GET /service/training/tasks/{id}/gate` (редкий синхронный
  запрос раз в этап, гонять его через очередь избыточно).
- **Задача обучения и обученная модель — одна сущность (`DetectionModel`).**
  Её `id` — сквозной `task_id` очередей и шлюза; в ней же статус обучения,
  учтённые эпохи, метрики и ссылка на файл весов. Отдельной таблицы задач нет —
  статус не дублируется и не синхронизируется между таблицами. Сервис обучения
  пишет прогон в `{S3_MODELS_BUCKET}/{task_id}/run/`, поэтому все файлы прогона
  принадлежат модели и удаляются вместе с ней по префиксу `{model_id}/`.
- **Шлюз только останавливает обучение.** `GET /service/training/tasks/{id}/gate`
  отвечает `STOP`, если модель удалена или статус терминальный, иначе
  `CONTINUE`. Баланс и учёт этапа (`last_stage` / `epochs_done`) решение
  не меняют: обучение уже оплачено при запуске. `last_stage` остаётся в
  запросе для совместимости с сервисом обучения.
- **Оплата — целиком до запуска и не ниже нуля.** `charge_tokens` списывает
  сумму, только если её хватает, и блокирует строку пользователя до конца
  транзакции (два одновременных запуска не затирают друг друга). Если токенов
  не хватает, обучение не создаётся (`402`). Если задачу не удалось поставить
  в очередь или обучение завершилось `FAILED`, списанная сумма возвращается.
  Остановка пользователем (`STOPPED_BY_USER`) стоимость не возвращает.
- **Дедупликация обратной очереди — в Redis**, TTL задаётся `PROCESSED_MESSAGE_TTL_SEC`
  (по умолчанию 10 часов). Postgres остаётся источником истины по балансу и
  статусам; Redis используется только для «видели ли мы это сообщение».
- **Тариф — произведение мультипликаторов** (модель, режим, число изображений,
  эпохи; см. 11.4). Значения лежат в diskcache и при первом старте заполняются
  из пресета; каталог задаёт `DISKCACHE_DIR`.
- Служебные эндпоинты этой итерации (`/service/*`, `/user/{id}/increaze_balance`)
  **без строгой авторизации** — помечены `TODO` в коде, закрываются отдельной
  задачей (сервис‑токен).

Не входит в текущий контур: квантование, экспорт под NPU, шаринг, платежи
(эквайринг), верификация почты. Обучение и токены — реализованы как MVP
(раздел 11): стоимость считается и списывается до запуска, при `FAILED`
возвращается. Redis‑зеркало баланса и DLQ/retry — следующий шаг.

---

## 1. Назначение системы

Backend является частью большого проекта по разработке бортовых систем ИИ для БАС
(аэрофотосъёмка, ДЗЗ, 3D‑картография, расчёт NDVI). Одна из целей проекта —
**программное обеспечение для обучения и бесшовной интеграции нейронных сетей на
бортовой вычислитель (NPU Rockchip)**.

Данный сервис (`stp-backend`, он же `markup_app`) отвечает за «входную» часть
NoCode‑пайплайна:

- управление **пользователями** платформы;
- организацию **проектов** пользователя;
- сбор и хранение **исходных данных** (изображения в объектном хранилище S3);
- ведение **датасетов** и **разметки** (в частности, формат COCO) как основы для
последующего обучения.

Последующие стадии (обучение, квантование, экспорт под NPU) в текущем контуре
только предполагаются архитектурой, но ещё не реализуются.

---

## 2. Общие архитектурные принципы

Система построена как **слоистое (layered) приложение** с явным разделением
ответственности и внедрением зависимостей «сверху вниз».

1. **Слоистость.** Поток данных идёт по цепочке
  `API (router) → Service → (Client | Repository) → внешняя система / БД`.
   Роутеры не знают про БД/S3 напрямую — только через сервис.
2. **Композиция вместо наследования** для бизнес‑логики. Сервис (`DataService`)
  получает клиентов и репозитории в конструкторе и комбинирует их методы.
3. **Программирование от протоколов (интерфейсов).** Для каждого слоя объявлен
  `Protocol`/абстрактный класс с типовыми исключениями:
  - `ClientProtocol` — клиенты внешних систем;
  - `RepoProtocol` — репозитории БД;
  - `ServiceProtocol` — сервисы бизнес‑логики;
  - `ComponentProtocol` — ядерные компоненты приложения;
  - `SystemStateBaseAppProtocol` — само приложение.
4. **Явное внедрение зависимостей (DI)** в `src/depends.py`: там создаются
  синглтоны клиентов, репозиториев, сервисов и функции‑провайдеры
   (`get_data_service`) для FastAPI `Depends`.
5. **Управление жизненным циклом приложения** вынесено в `app_core`:
  приложение — это «комплекс сервисов» (uvicorn + S3 + возможно очереди/оплата),
   у которого есть единые процедуры `on_startup` / `on_shutdown`.
6. **Конфигурация через окружение** (`pydantic-settings`, файл `.env`),
  с валидацией на старте.
7. **Единый формат ответа API** через `BaseResponseDTO` (наследование DTO).

---

## 3. Технологический стек


| Область                   | Технология                                          |
| ------------------------- | --------------------------------------------------- |
| Web / ASGI                | FastAPI 0.141, Starlette, Uvicorn                   |
| Аутентификация            | HTTP Basic (через `Depends`), роли `UserRole`       |
| Валидация / DTO           | Pydantic 2.x, pydantic-settings                     |
| БД                        | PostgreSQL через SQLAlchemy 2.0 (+ psycopg2-binary), `labels_json` → JSON/JSONB |
| Объектное хранилище       | VersityGW (S3 + POSIX) через boto3, path-style SigV4 |
| Кэш / временное состояние | Redis (также дедуп обратной очереди, раздел 11)     |
| Очереди                   | Kafka (`faststream[kafka]` + `aiokafka`), SASL_PLAINTEXT |
| WebSocket                 | `websockets` (используется uvicorn для upgrade `/user/status`) |
| Логирование               | loguru                                              |


Замечание: текущий стек драйверов **синхронный** (psycopg2, boto3, redis‑sync,
Kafka‑клиент — sync‑фасад поверх внутреннего asyncio‑потока), хотя FastAPI/uvicorn
работают в асинхронном контексте.

---

## 4. Структура пакетов

```
stp-backend/
├── main.py                      # Точка входа: init() + start_app()
├── requirements.txt
├── .env                         # Переопределение настроек (дефолты — в env_container)
├── scripts/
│   └── create_superuser.py      # Консольное создание пользователя с ролью ADMINISTRATOR
└── src/
    ├── app.py                   # Сборка приложения markup_app, on_startup/on_shutdown
    ├── depends.py               # DI-контейнер: клиенты/репозитории/сервисы + init-хронология
    ├── env_container.py         # EnvConfig (pydantic-settings): БД, API, S3, Redis
    │
    ├── app_core/                # Ядро приложения: запуск/остановка «комплекса сервисов»
    │   ├── system_state_app.py  #   SystemStateBaseApp — оркестратор (uvicorn + демоны)
    │   ├── app_protocol.py      #   Протокол приложения + типы исключений
    │   └── app_components/      #   Движки ядра, применяемые ко всему приложению
    │       ├── fastapi_cmp.py   #     FastApiComponent (FastAPI + регистрация роутеров)
    │       ├── consumer_cmp.py  #     QueueConsumerComponent — демон-супервайзер циклов (11.2)
    │       └── cmp_protocol.py  #     ComponentProtocol
    │
    ├── api/                     # HTTP-слой: роутеры по зонам ответственности
    │   ├── auth.py              #   Зависимости Basic-auth: get_current_user, require_role
    │   ├── errors.py            #   Централизованный перевод исключений сервиса в HTTP
    │   ├── user_router.py       #   /user   регистрация, аутентификация, удаление, баланс (11.5)
    │   ├── model_router.py      #   /user/{id}/project/.../dataset/.../model  запуск/список моделей (11.5)
    │   ├── project_router.py    #   /project (+ label_router, dataset_router)
    │   ├── label_router.py      #   /project/{project_id}/label  классы проекта
    │   ├── dataset_router.py    #   /project/{project_id}/dataset (+ image_router)
    │   ├── image_router.py      #   .../dataset/{dataset_id}/image  изображения датасета
    │   ├── markup_router.py     #   .../image/{file_id}/coco  разметка COCO изображения
    │   ├── s3_router.py         #   /user/s3  личное хранилище файлов (file_router)
    │   ├── service_router.py    #   /service  шлюз обучения: gate, stop (11.5)
    │   └── status_ws_router.py  #   WebSocket /user/status: баланс + статусы обучений (11.6)
    │
    ├── services/               # Бизнес-логика (композиция клиентов/репозиториев)
    │   ├── data_service.py      #   DataService: по методу на каждый эндпоинт; расчёт и списание токенов (11.4)
    │   ├── diskcache_service.py #   DiskcacheService: мультипликаторы стоимости обучения (11.4)
    │   ├── training_service.py  #   TrainingService: очереди, шлюз, запуск с оплатой (11.3)
    │   └── service_protocol.py  #   ServiceProtocol + типы исключений сервиса
    │
    ├── clients/                # Клиенты внешних систем и др. микросервисов
    │   ├── versitygw_client.py  #   VersityGWClient (S3-объекты + POSIX-пути + presigned HTTPS)
    │   ├── redis_client.py      #   RedisClient (set/get с TTL; register_processed — дедуп, 11.2)
    │   ├── kafka_client.py      #   KafkaClient: create_topic/create_message/read_message/
    │   │                        #     consume_message (групповой консьюмер с offset, 11.2)
    │   ├── diskcache_client.py  #   DiskcacheClient: локальный Index для мультипликаторов (11.4)
    │   └── client_protocol.py   #   ClientProtocol + исключения
    │
    ├── db/                     # Слой персистентности
    │   ├── db_client.py         #   DBEngineHolder + DBSessionMaker (сессия-транзакция)
    │   ├── models/              #   ORM-модели SQLAlchemy
    │   │   ├── base_model.py    #     Base / BaseModel (declarative_base)
    │   │   ├── user_model.py    #     UserModel (..., available_tokens: default 1000)
    │   │   ├── project_model.py #     ProjectModel (id, user_id, project_name, project_type)
    │   │   ├── project_label.py #     ProjectLabel (+ MAX_PROJECT_LABELS = 80)
    │   │   ├── dataset_model.py #     DatasetModel (id, project_id, dataset_name, last_edit_time)
    │   │   ├── s3_file_model.py #     S3FileModel (id, user_id, s3_link, s3_posix, s3_key, s3_bucket, content_type)
    │   │   ├── markup_model.py  #     MarkupModel (labels_json: JSONB, + EMPTY_MARKUP)
    │   │   └── detection_model.py #   DetectionModel — модель = задача обучения: статус, эпохи, tokens_spent, метрики, файл .pt (11.2)
    │   └── repos/              #   Репозитории (create_table + доступ к данным)
    │       ├── repo_protocol.py #     RepoProtocol + типы исключений
    │       ├── base_repo.py     #     BaseRepo: общая реализация create_table
    │       ├── user_repo.py     #     UserRepo: create/get/delete/list + баланс токенов (11.4)
    │       ├── project_repo.py       #  (CRUD — контур датасетов)
    │       ├── project_label_repo.py #  (CRUD — контур датасетов)
    │       ├── dataset_repo.py       #  (CRUD — контур датасетов)
    │       ├── s3_file_repo.py       #  (CRUD — контур датасетов)
    │       ├── markup_repo.py        #  (CRUD — контур датасетов; + состав датасета для обучения)
    │       └── detection_model_repo.py # модели/обучения: создание, поэтапное обновление, статус (11.2)
    │
    ├── dto/                    # Pydantic-DTO запросов/ответов
    │   ├── api_core_dto.py      #   BaseResponseDTO (route, success, context)
    │   ├── user_dto.py          #   UserCreateDTO / UserDTO / IncreaseBalanceDTO / ответы
    │   ├── training_dto.py      #   DTO очередей, шлюза и статуса обучения (11.2)
    │   ├── billing_dto.py       #   TokenBillingDTO / BillingResultDTO / ответ /model/cost (11.4)
    │   └── _info.md
    │
    └── tools/                  # Служебные утилиты, не связанные с бизнес-логикой
        ├── ml_task.py          #   Enum MLTask: DETECTION/SEGMENTATION/DEPTH_ESTIMATION
        ├── user_role.py        #   Enum UserRole: ADMINISTRATOR/CONSUMER
        ├── content_type.py     #   Enum ContentType: IMAGE/MODEL (тип объекта в S3)
        ├── model_type.py       #   Enum ModelType: пока только YOLOV5_S = 'YOLOv5-s'
        ├── trainer_type.py     #   Enum TrainerType: SFT (как в STPToolkit)
        ├── training_mode.py    #   Enum TrainingMode: quick_probe / frozen_backbone / full_finetune
        ├── conversion_mode.py  #   Enum ConversionMode: precision / balanced / simplified (экспорт, следующий этап)
        ├── training_status.py  #   Enum TrainingStatus + TERMINAL_TRAINING_STATUSES (11.3)
        ├── train_mode_preset.py #  Пресет эпох режима; им же пользуется расчёт стоимости (11.4)
        ├── billing_preset.py   #   Стартовые мультипликаторы стоимости, если в diskcache их ещё нет (11.4)
        ├── security.py         #   Хэширование и проверка паролей (bcrypt)
        └── _info.md

test/
└── training_mock.py            # Мокап сервиса обучения (без GPU) для проверки контура;
                                 #   настоящий сервис — stp-trainer (11.7)
```

### Назначение слоёв (сводно)

- **`app_core`** — «как приложение живёт»: инициализация, параллельный запуск
  сервисов (`asyncio.gather`), корректная остановка. Расширяемо под S3-сервис,
  очереди, оплату и т.п.
- **`app_core/app_components`** — базовые движки, действующие на всё приложение
  (напр. `FastApiComponent` регистрирует роутеры, в будущем — глобальная
  обработка ошибок, middleware).
- **`api`** — только транспорт: приём/валидация запроса, вызов сервиса, возврат
  DTO. Роутеры делятся по зоне ответственности; префикс версии (`/vN`) пока не
  вводится (см. раздел 0).
- **`services`** — вся бизнес‑логика; единственный слой, комбинирующий клиентов и
  репозитории.
- **`clients`** — доступ к внешним, независимо развёрнутым системам (S3, Redis,
  Kafka, другие микросервисы).
- **`db`** — модели, сессии и репозитории PostgreSQL.
- **`dto`** — контракты данных (Pydantic), с иерархией наследования от
  `BaseResponseDTO`.
- **`tools`** — переиспользуемые утилиты вне бизнес‑логики (enum'ы `MLTask`,
  `UserRole`, `ContentType`).

---

## 5. Жизненный цикл приложения

```
main.py
  └─ markup_app.init()          → on_startup()  (инициализация клиентов/компонентов/сервисов)
  └─ markup_app.start_app()      → asyncio.run(__startup_pipeline)
                                     ├─ server_task     → uvicorn.Server(FastApiComponent).serve()
                                     └─ component_tasks → QueueConsumerComponent.run() (демоны, 11.7)
       (сигнал/сервер остановлен) → request_stop() у демонов → gather их завершения
  (KeyboardInterrupt или выход)  → on_shutdown()  (в finally, гарантированно)
```

- `SystemStateBaseApp` получает host/port, `FastApiComponent`, колбэки
  старта/остановки и список **фоновых компонентов** (`background_components`) —
  у каждого есть `async run()` и `request_stop()`.
- `__startup_pipeline` запускает uvicorn и каждый фоновый компонент как
  отдельные задачи `asyncio.gather`; когда `server_task` завершается (штатная
  остановка uvicorn по сигналу), демонам рассылается `request_stop()`, и
  пайплайн дожидается их выхода — только после этого выполняется `on_shutdown`.
  Это заложено под несколько параллельных демонов, не только под потребитель
  обратной очереди обучения.
- `FastApiComponent.on_startup_initialization(routers_list)` подключает список
  роутеров к FastAPI‑приложению.
- **Важно:** ранее `main.py` поднимал `FastApiComponent` напрямую через
  uvicorn‑фабрику (`uvicorn.run('main:create_app', factory=True, reload=...)`),
  и `SystemStateBaseApp`/`app.py` фактически не использовались. Начиная с
  контура обучения (раздел 11) точка входа — только через оркестратор: демону
  обратной очереди нужен процесс, живущий в одном событийном цикле с uvicorn.
  Побочный эффект — **авто‑reload uvicorn в этом режиме недоступен** (см. 10).

---

## 6. Модель данных

Иерархия сущностей (по ORM‑моделям и вложенности роутеров):

```
User (владелец)
  ├─ Project                     (project.user_id → user.id;  project.project_type: MLTask)
  │    ├─ ProjectLabel           (project_label.project_id → project.id)   # классы проекта
  │    └─ Dataset                (dataset.project_id → project.id)
  │         ├─ Markup            (markup.dataset_id → dataset.id)          # членство файла в датасете
  │         │    └─ S3File       (markup.s3_file_id → s3_file.id;  s3_file.user_id → user.id)
  │         └─ DetectionModel    (detection_model.dataset_id → dataset.id) # модель = задача обучения (11.2)
  │              └─ S3File       (detection_model.s3_file_id → s3_file.id, content_type = MODEL)
  └─ DetectionModel              (detection_model.user_id → user.id)       # владелец; с его баланса списывается tokens_spent при запуске
```


| Сущность       | Поля (текущие)                                                       | Смысл                                         |
| -------------- | -------------------------------------------------------------------- | --------------------------------------------- |
| `UserModel`    | `id, login, mail, user_name, password_hash, role: UserRole, active, s3_logo_link, s3_logo_key, available_tokens (default 1000), created_at` | Пользователь платформы (аватар в S3: ссылка + ключ; баланс токенов) |
| `ProjectModel` | `id, user_id, project_type: MLTask` (неизменяем после создания)      | Проект; тип задачи задаётся на уровне проекта |
| `ProjectLabel` | `id, project_id, label_name, label_index, label_color`               | Класс проекта; цвет — hex RGB (`RRGGBB`)      |
| `DatasetModel` | `id, project_id`                                                     | Датасет внутри проекта                        |
| `S3FileModel`  | `id, user_id, s3_link, s3_posix, s3_key, s3_bucket, content_type`   | Объект в VersityGW (изображение или модель `.pt`); `s3_bucket = NULL` — бакет по умолчанию |
| `MarkupModel`  | `id, s3_file_id, dataset_id, labels_json`                            | Разметка изображения внутри датасета          |
| `DetectionModel` | `id (= task_id), user_id, dataset_id, s3_file_id (SET NULL), model_type: ModelType, train_type: TrainerType, train_mode: TrainingMode, train_params: JSONB, status: TrainingStatus, epochs_done, epochs_target (NOT NULL, из запроса), tokens_spent (default 0), metrics: JSONB, metrics_history: JSONB, created_at, updated_at` | Модель и её обучение на весь прогон: статус для шлюза, учтённые эпохи, списанная при запуске стоимость (`tokens_spent`, обнуляется при возврате), результат последнего этапа и история метрик; подробнее — 11.2 |


### 6.1. Тип задачи проекта (`MLTask`)

Тип CV‑задачи хранится **на уровне проекта** (`project_type`), а не датасета. Enum
`MLTask` (`src/tools/ml_task.py`): `DETECTION = 'DET'`, `SEGMENTATION = 'SEG'`,
`DEPTH_ESTIMATION = 'MDE'`. Все датасеты и классы внутри проекта относятся к этому
типу задачи. **Тип задачи неизменяем после создания проекта** (менять нельзя).

### 6.2. Классы проекта (`ProjectLabel`)

Классы (метки) заданы **на уровне проекта** и переиспользуются всеми его
датасетами. Ограничения (из комментариев к модели):

- не более **80** меток на один проект. Ограничение осознанное: в свободный доступ
  планируется предобученная **YOLO на 80 базовых классах**, поэтому число классов
  не должно превышать 80;
- пара `(project_id, label_index)` уникальна — `label_index` играет роль индекса
  класса в пространстве проекта и **соответствует `category_id` в COCO‑разметке**.
  Индекс **назначается автоматически** (наименьший свободный в `[0, 80)`);
  при обновлении класса не меняется;
- `label_color` — ровно 6 символов `0-F` (`RRGGBB`), без `#`. В API поле
  обязательное; `DEFAULT_LABEL_COLOR = 0000FF` (синий) — только `server_default`
  колонки, чтобы `ADD COLUMN` прошёл на непустой таблице.

### 6.3. Файлы, разметка и членство в датасете

`Markup` — это связка «изображение ↔ датасет»; именно её наличие определяет
членство файла в датасете. Логика жизненного цикла (из комментариев к моделям):

- Файл сначала грузится в S3; при успехе создаётся `S3FileModel`, и сразу к нему
создаётся `Markup` с **пустой разметкой по умолчанию** (файл без аннотаций —
это валидное состояние «есть в датасете, но не размечен»).
- **Наличие файла в датасете = наличие `Markup`.** Нет `Markup` — файла в датасете
нет.
- Один `S3FileModel` может переиспользоваться несколькими датасетами: при
**мердже** во втором датасете появляется новый `Markup`, ссылающийся на тот же
`S3FileModel`.
- **Удаление файла из датасета** (в рамках одной транзакции): если на
`S3FileModel` ссылается более одного `Markup` — удаляется только `Markup`
выбранного датасета; если ссылка единственная — удаляются и `Markup`, и
`S3FileModel` (а также объект в S3).
- То же правило действует **при каскадах**: удаление датасета или проекта
убирает записи `S3FileModel` и объекты S3 для файлов, потерявших последнюю
ссылку. Иначе каскад `ON DELETE CASCADE` снёс бы только `Markup`, оставив файлы,
не принадлежащие ни одному датасету.
- Модели датасета (`DetectionModel`) при удалении датасета, проекта или
пользователя уходят каскадом; их файлы весов (`S3FileModel`) удаляются в той же
транзакции, а прогоны — из бакета моделей целиком, по префиксу `{model_id}/`
(веса, `results.csv`, графики и прочие файлы сервиса обучения).
- Объект в S3 удаляется **после** успешного коммита транзакции, а при сбое записи
в БД загруженный объект убирается компенсирующим действием. Если удаление в S3
не удалось, операция не срывается — расхождение пишется в лог.
- `S3FileModel` хранит адреса объекта: `s3_link` — HTTPS-ссылка VersityGW для
  отдачи наружу/фронту, `s3_posix` — путь к тому же файлу на общем диске,
  `s3_key` и `s3_bucket` — координаты для внутреннего взаимодействия с S3.
- `labels_json` хранит аннотации в **фиксированной схеме COCO** (единый формат
  обмена backend↔frontend). Поле реализуется типом **`JSON`/`JSONB`**, а не
  `String`: это даёт валидацию синтаксиса на уровне БД, индексацию и запросы по
  содержимому разметки без десериализации на стороне приложения.

### 6.4. Тип контента и владение файлом (`content_type`, `user_id`)

- `S3FileStorage` универсален: изображения и обученные модели (а на втором
  этапе — квантованные) хранятся одинаково. Различие фиксируется полем
  `content_type` (enum `ContentType`: `IMAGE`, `MODEL`). `MODEL` — файл весов,
  который бэкенд регистрирует по чекпоинту из обратной очереди.
- `S3FileModel.user_id` — **владелец** файла. Поле заложено под будущий шаринг:
  при шаринге датасета исходный файл продолжает храниться у загрузившего его
  пользователя и занимать его дисковую квоту (в рамках подписки). Владелец сможет
  удалить свой файл из «облака», и тогда он исчезнет и у других пользователей,
  использовавших этот объект.

---

## 7. Слой API (иерархия роутеров)

Текущая вложенность (без версии `/vN`, добавляется позднее):

```
/user                                          # регистрация, аутентификация, роли
/user/s3                                        # личное хранилище файлов пользователя
/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model   # запуск и список моделей (11.5)
/project
  ├─ /{project_id}/label                        # классы проекта (COCO categories)
  └─ /{project_id}/dataset
        └─ /{dataset_id}/image                   # изображения в датасете (членство)
              └─ /{file_id}/coco                 # разметка COCO этого изображения
```

Разделение сущностей (см. 6.3): `image` — членство файла в датасете (строка
`Markup`), `coco` — разметка этого изображения (её `labels_json`), а `/user/s3` —
физический объект `S3FileModel`, сквозной по всем датасетам. Изображение внутри
датасета адресуется по `file_id` (пара `(dataset_id, file_id)` уникальна),
поэтому отдельный `markup_id` в API не нужен.

**Пользователи**

| Метод | Путь | Доступ | Назначение |
|---|---|---|---|
| `POST`   | `/user/register`   | публичный | Регистрация (роль всегда `CONSUMER`), `201` |
| `GET`    | `/user/auth`       | Basic     | Проверка учётных данных |
| `GET`    | `/user/ws-ticket`  | Basic     | Одноразовый ticket (60 с) для браузерного WebSocket `/user/status` |
| `GET`    | `/user/me`         | Basic     | Текущий пользователь |
| `GET`    | `/user/list`       | `ADMINISTRATOR` | Список пользователей |
| `PUT`    | `/user/{user_id}/avatar` | владелец или `ADMINISTRATOR` | Смена аватара (`multipart/form-data`) |
| `DELETE` | `/user/{user_id}`  | владелец или `ADMINISTRATOR` | Удаление пользователя |
| `POST`   | `/user/{user_id}/increaze_balance` | открыт (mock, `TODO` авторизация) | Пополнение баланса токенов — для тестов биллинга (11.5) |
| `GET`    | `/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model/train-presets` | Basic | Режимы обучения и базовые пресеты «режим + рекомендованное число эпох» (11.5) |
| `POST`   | `/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model/cost` | владелец или `ADMINISTRATOR` | Стоимость обучения при выбранных настройках, без списания (11.5) |
| `POST`   | `/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model` | владелец или `ADMINISTRATOR` | Запуск обучения: стоимость списывается сразу, `201`; `402`, если токенов не хватает (11.5) |
| `GET`    | `/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model` | владелец или `ADMINISTRATOR` | Список моделей/обучений по датасету (без POSIX) |
| `GET`    | `/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model/{model_id}` | владелец или `ADMINISTRATOR` | Модель и результаты обучения: только S3-ссылка на чекпоинт |
| `WS`     | `/user/status`     | `?ticket=` с `GET /user/ws-ticket`, либо Basic в заголовке `Authorization` | Баланс + статусы обучений пользователя, снимок раз в 2с (11.6) |

Аватар (`s3_logo_link` — публичная ссылка, `s3_logo_key` — ключ объекта): при смене
новое изображение сначала грузится в S3, ссылка/ключ пишутся в БД, и лишь после
успешного коммита прежний объект удаляется из S3. При удалении пользователя из S3
убираются и аватар, и все его файлы `S3FileModel` (строки уходят каскадом, объекты —
компенсирующим удалением после коммита).

**Проекты и классы**

| Метод | Путь | Назначение |
|---|---|---|
| `POST`   | `/project`                             | Создание проекта с выбором `MLTask`, `201` |
| `GET`    | `/project`                             | Список своих проектов |
| `GET`    | `/project/{project_id}`                | Проект по идентификатору |
| `PATCH`  | `/project/{project_id}`                | Переименование (тип задачи не принимается) |
| `DELETE` | `/project/{project_id}`                | Удаление проекта со всем содержимым |
| `POST`   | `/project/{project_id}/label`          | Новый класс; `label_index` назначается автоматически |
| `GET`    | `/project/{project_id}/label`          | Классы проекта по возрастанию индекса |
| `PUT`    | `/project/{project_id}/label/{label_id}` | Имя и цвет; индекс не меняется |
| `DELETE` | `/project/{project_id}/label/{label_id}` | Удаление класса |

**Датасеты и разметка**

| Метод | Путь | Назначение |
|---|---|---|
| `POST`   | `/project/{project_id}/dataset`                        | Создание датасета, `201` |
| `GET`    | `/project/{project_id}/dataset`                        | Датасеты проекта |
| `GET`    | `/project/{project_id}/dataset/{dataset_id}`           | Датасет по идентификатору |
| `PATCH`  | `/project/{project_id}/dataset/{dataset_id}`           | Переименование |
| `DELETE` | `/project/{project_id}/dataset/{dataset_id}`           | Удаление датасета с разметкой |

**Изображения и разметка (внутри датасета)**

| Метод | Путь | Назначение |
|---|---|---|
| `POST`   | `.../dataset/{dataset_id}/image`                       | `multipart/form-data`: загрузка изображения в датасет, `201` |
| `GET`    | `.../dataset/{dataset_id}/image`                       | Состав датасета: изображения + разметка + `s3_link` |
| `DELETE` | `.../dataset/{dataset_id}/image/{file_id}`             | Исключение изображения из датасета (правила 6.3) |
| `GET`    | `.../dataset/{dataset_id}/image/{file_id}/coco`        | Разметка изображения |
| `PUT`    | `.../dataset/{dataset_id}/image/{file_id}/coco`        | Полная замена разметки |

**Личное хранилище файлов**

| Метод | Путь | Назначение |
|---|---|---|
| `GET`    | `/user/s3`            | Все объекты пользователя (сквозной каталог) |
| `GET`    | `/user/s3/{file_id}`  | Метаданные объекта (только владелец) |
| `DELETE` | `/user/s3/{file_id}`  | **Полное** удаление файла: каскадом из всех датасетов + из S3 |

Два разных удаления: `DELETE .../image/{file_id}` снимает файл с **одного**
датасета (объект в S3 удаляется, только если это была последняя ссылка);
`DELETE /user/s3/{file_id}` удаляет сам объект и все его вхождения во все датасеты.

**Обучение и биллинг** (служебный роутер `/service`, подробнее — раздел 11)

| Метод | Путь | Доступ | Назначение |
|---|---|---|---|
| `GET`  | `/service/training/tasks/{task_id}/gate?last_stage=N` | открыт (`TODO` сервис‑токен) | Шлюз этапа: `CONTINUE`/`WAIT`/`STOP`. Баланс не решает — обучение оплачено при запуске |
| `POST` | `/service/training/tasks/{task_id}/stop`              | открыт (`TODO` сервис‑токен) | Досрочное завершение задачи пользователем |

Постановка задачи в обучение для пользователя — `POST /user/{user_id}/project/{project_id}/dataset/{dataset_id}/model` (Basic, владелец или администратор). Служебный `/service` — только для сервиса обучения (шлюз и остановка), не для старта.

Доступ ко всем ресурсам проекта — **у владельца** (администратор видит всё).

Коды ошибок: `401` — неверные учётные данные, `402` — не хватает токенов на
запуск обучения, `403` — чужой ресурс, `404` — ресурс не найден (в т.ч. если
вложенность пути не совпадает: датасет не принадлежит проекту), `409` —
конфликт уникальности, `422` — ошибка валидации DTO, разметки или пустой
датасет при расчёте стоимости, `502` — сбой хранилища.

- Вложенность роутеров: `project_router` включает `label_router` и
`dataset_router`; `dataset_router` включает `image_router`; `image_router`
включает `coco_markup_router` — URL отражает иерархию данных. `file_router`
(`/user/s3`) регистрируется отдельно.
- **Теги** заданы только на роутерах верхнего уровня (`user_router`,
`project_router`, `file_router`, `model_router`); вложенные роутеры тегов не имеют,
поэтому в Swagger каждая операция попадает ровно в одну группу (без задвоения).
`model_router` подключается в `user_router` с префиксом
`/{user_id}/project/{project_id}/dataset/{dataset_id}` и тегом «Обучение моделей».
- Все ответы, **включая ошибки**, имеют форму `BaseResponseDTO`
(`route`, `success`, `context`).

### 7.1. Разделение ответственности роутер ↔ сервис

- В роутере — **только транспорт, валидации и проверки** (в т.ч. авторизация),
  бизнес‑логики в роутере нет.
- На **каждый** API‑эндпоинт заводится **отдельная** функция в `DataService` —
  чтобы бизнес‑логика жила в сервисе и была упорядочена.
- Проверка **владения** ресурсом требует обращения к БД, поэтому живёт в сервисе
  (`__get_owned_project` / `__get_owned_dataset` / `__get_owned_markup`). Эти же
  методы проверяют согласованность пути: датасет должен принадлежать проекту из
  URL, разметка — датасету, иначе `404`.
- Ошибки сервиса переводятся в HTTP‑коды **централизованно**
  (`src/api/errors.py`, регистрация в `init_components`) — это зона
  ответственности fastapi‑компонента «массовая обработка ошибок». Благодаря
  этому роутеры не содержат повторяющихся `try/except`.
- Проверки роли выделены в зависимости и подключаются через `Depends`.
  Ориентировочная форма обработчика:

```python
async def create_smth(
    smth_dto: SmthDTO,
    data_service: DataService = Depends(get_data_service),
    current_user: User = Depends(require_role(UserRole.ADMINISTRATOR)),
):
    ...
```

### 7.2. Авторизация и доступ

- Аутентификация — **HTTP Basic**; идентификация пользователя и его роли —
  через `Depends` (`current_user`, `require_role(...)`).
- В текущем контуре доступ — **только для владельца**: пользователь видит и меняет
  лишь свои проекты/датасеты/файлы.
- **Шаринг** проектов и датасетов — будущий этап. Он потребует механизма
  эффективного копирования проектов/датасетов, аналогичного связке
  `Markup`/`S3FileStorage` (копируются ссылки/разметка, а не сами объекты S3).
  Этот механизм пока не спроектирован; на уровне БД он частично предусмотрен
  (владелец файла `S3FileModel.user_id`).

---

## 8. Типовые сценарии (целевые для текущего контура)

1. **Регистрация/логин пользователя**
  `POST /user ... → DataService → UserRepo → UserModel` (+ хэш пароля, выдача токена).
2. **Создание проекта** (с выбором типа задачи `MLTask`)
  `POST /project → DataService → ProjectRepo → ProjectModel(user_id, project_type)`.
3. **Заведение классов проекта**
  `POST /project/{pid}/labels → ProjectLabel(project_id, label_name, label_index)`
   (проверка лимита ≤ 80 и уникальности `label_index`).
4. **Создание датасета**
  `POST /project/{id}/dataset → DataService → DatasetRepo → DatasetModel(project_id)`.
5. **Загрузка изображения в датасет** (одна логическая операция)
  `VersityGWClient.upload_bytes(...)` → при успехе `S3FileModel(s3_link, s3_posix)` → сразу
   `MarkupModel(s3_file_id, dataset_id, labels_json=пусто)`.
6. **Добавление/обновление разметки COCO**
  `.../coco → DataService → MarkupRepo` — обновление `labels_json`, где
  `category_id` ссылается на `ProjectLabel.label_index`.
7. **Мердж датасетов** (в пределах одного проекта) **/ удаление файла** — по
  семантике из раздела 6.3.

Каждый из сценариев в роутере ограничен валидацией и проверками доступа, а
собственно логика вынесена в соответствующую функцию `DataService` (см. 7.1).

---

## 9. Инициализация и сборка приложения (DI)

`src/depends.py` — DI‑контейнер. Содержимое разложено по четырём блокам:

1. **Компоненты нижнего уровня** — `DBEngineHolder`/`DBSessionMaker`, семь
   репозиториев (включая `DetectionModelRepo`), `VersityGWClient`, `RedisClient`,
   `KafkaClient`, `DiskcacheClient`, `FastApiComponent`, `QueueConsumerComponent`.
   Кортеж `ORDERED_REPOS` задаёт порядок создания таблиц по зависимостям внешних
   ключей (`detection_model_repo` — последним: его FK ссылаются на
   `user`/`dataset`/`s3_file`).
2. **Сервисы** — `DiskcacheService`, `DataService` и `TrainingService` собираются
   композицией: клиенты и репозитории передаются внутрь. `DataService` считает
   и списывает стоимость обучения (`DiskcacheService` + `UserRepo` + `MarkupRepo`)
   и знает оба бакета: изображений и моделей (для удаления прогонов вместе с
   датасетом). `TrainingService` держит транспорт (`KafkaClient`/`RedisClient`/
   `VersityGWClient`), репозитории и `DataService`: оплату он не считает сам,
   а вызывает `pay_tokens` / `get_tokens_coast` (11.3, 11.4).
3. **Функции инициализации** — хронология старта:

| Функция | Что делает |
|---|---|
| `init_storage()`   | создаёт таблицы и добавляет недостающие колонки модели (порядок FK) |
| `init_clients()`   | подключает S3 и diskcache (без мультипликаторов приложение не стартует); Redis и Kafka — опционально (недоступность не блокирует старт) |
| `init_services()`  | `DiskcacheService` заполняет мультипликаторы из пресета, если ключей ещё нет; затем `DataService` и `TrainingService` (идемпотентно создаёт топики Kafka) |
| `init_components()`| регистрирует роутеры (включая `service_router`, `status_ws_router`) и конфигурирует `QueueConsumerComponent` |
| `init_applications()` | вызывает всё перечисленное по порядку |
| `shutdown_applications()` | освобождает пул соединений БД |

4. **Провайдеры** — `get_data_service()` и `get_training_service()` отдают
   синглтоны сервисов в роутеры через `Depends`.

`app.py` импортирует `init_applications` / `shutdown_applications` и передаёт их, а
также `queue_consumer_component`, в `SystemStateBaseApp` (`on_startup`/`on_shutdown`
и `background_components` — см. раздел 5).

> Импорт роутеров внутри `init_components()` намеренно отложенный: роутеры сами
> зависят от провайдеров `depends.py`, и импорт на уровне модуля создал бы цикл.

---

## 10. Оценка готовности к реализации (контур «пользователи + датасеты»)

### Запуск проекта (полностью, включая контур обучения)

Порядок: **инфраструктура (Postgres, Redis, Kafka) → зависимости Python → .env →
приложение → (опционально) мокап сервиса обучения**.

**1. Postgres** (создать БД один раз):

```bash
psql -h localhost -U postgres -c 'CREATE DATABASE "stp-backend";'
```

**2. Redis и Kafka** — подняты как отдельные docker‑compose проекты в `infra/`:

```bash
cd infra/redis && docker compose up -d && cd -
cd infra/kafka && docker compose up -d && cd -
```

Оба **опциональны для старта** приложения (см. `init_clients()`, раздел 9):
если Redis или Kafka недоступны, `main.py` всё равно поднимется, но контур
обучения (11) работать не будет — дедуп, шлюз и демон обратной очереди зависят
от Redis/Kafka.

**3. Python‑окружение:**

```bash
pip install -r requirements.txt   # включает faststream[kafka] (aiokafka) и websockets
```

**4. `.env`** — переопределяет дефолты `env_container.py`. Для контура обучения
имеют значение (у всех есть рабочие дефолты, но пароли/хосты — под вашу
инфраструктуру):

```dotenv
# Redis (используется и как кэш, и как хранилище дедупа обратной очереди)
REDIS_HOST=localhost
REDIS_PORT=6379
REDIS_DB=0
REDIS_PASSWORD=changeme            # пусто, если Redis поднят без --requirepass

# Kafka
KAFKA_BOOTSTRAP_SERVERS=localhost:9092
KAFKA_USERNAME=stp
KAFKA_PASSWORD=changeme
KAFKA_TASKS_TOPIC=training-tasks
KAFKA_FEEDBACK_TOPIC=training-feedback
KAFKA_FEEDBACK_GROUP=stp-backend-feedback

# VersityGW — значения совпадают с stp-trainer/.env (общий POSIX-диск)
S3_ENDPOINT_URL=http://127.0.0.1:7070
S3_PUBLIC_ENDPOINT_URL=            # внешний HTTPS-адрес для ссылок (пусто -> S3_ENDPOINT_URL)
S3_ACCESS_KEY=stpadmin
S3_SECRET_KEY=stpadminsecret
S3_POSIX_ROOT=/path/to/versitygw/data
S3_DEFAULT_BUCKET=stp-datasets     # изображения (бэкенд создаёт бакет на старте)
S3_MODELS_BUCKET=stp-models        # модели (наполняет сервис обучения)
S3_LINK_TTL_SEC=3600               # TTL presigned-ссылок на модели в API

# Биллинг токенов
PROCESSED_MESSAGE_TTL_SEC=36000    # 10 часов — TTL дедупа обратной очереди в Redis
DISKCACHE_DIR=./cache              # каталог diskcache с мультипликаторами стоимости (11.4)
```

**5. Запуск приложения** — точка входа теперь идёт через оркестратор
`SystemStateBaseApp` (не через uvicorn‑фабрику, см. раздел 5):

```bash
python3 main.py
# http://0.0.0.0:8000  (Swagger — /docs)
# при старте: создаёт/дополняет таблицы (включая detection_model.tokens_spent),
# подключает S3/Redis/Kafka/diskcache, заполняет мультипликаторы стоимости,
# идемпотентно создаёт топики training-tasks и training-feedback,
# запускает демон QueueConsumerComponent рядом с uvicorn.
```

Важно: в этом режиме **`API_RELOAD` не работает** — программный запуск сервера
через оркестратор несовместим с uvicorn‑reload по import‑string (см. раздел 5).
Для разработки с hot‑reload API без контура обучения можно временно вернуться к
прежнему запуску FastAPI‑компонента напрямую через uvicorn‑фабрику.

**6. Администратор** (публичная регистрация создаёт только `CONSUMER`):

```bash
python3 scripts/create_superuser.py --login admin --mail admin@mail.ru --password foton313
```

**7. Мокап сервиса обучения** (отдельный процесс, эмулирует внешний сервис
обучения — см. 11.7). Требует, чтобы `main.py` уже был запущен (создал топики):

```bash
python3 -m test.training_mock
# слушает training-tasks, на каждую задачу отвечает в training-feedback
# этапами по 5 эпох; перед каждым этапом опрашивает HTTP-шлюз /service/.../gate
```

**Проверка контура обучения «руками»** (без мокапа, curl):

```bash
# баланс новому пользователю уже начислен по умолчанию (1000)
# стоимость при выбранных настройках — без списания
curl -u login:password -X POST \
  localhost:8000/user/<user_id>/project/<project_id>/dataset/<dataset_id>/model/cost \
  -H 'Content-Type: application/json' \
  -d '{"model":"YOLOv5-s","train_mode":"quick_probe","epochs":5}'
# запуск списывает эту стоимость сразу; 402 — токенов не хватает
curl -u login:password -X POST \
  localhost:8000/user/<user_id>/project/<project_id>/dataset/<dataset_id>/model \
  -H 'Content-Type: application/json' \
  -d '{"model":"YOLOv5-s","epochs":10}'
curl -u login:password \
  localhost:8000/user/<user_id>/project/<project_id>/dataset/<dataset_id>/model
curl -X POST localhost:8000/user/<user_id>/increaze_balance -d '{"amount": 500}'
curl "localhost:8000/service/training/tasks/<task_id>/gate?last_stage=0"
curl -X POST localhost:8000/service/training/tasks/<task_id>/stop
```

### Что уже готово (фундамент)

- Каркас слоёв и протоколов (clients / repos / services / components / app).
- Оркестрация запуска приложения и подключения роутеров.
- Рабочий `VersityGWClient` (S3 put/get/delete/list + POSIX-пути + presigned-ссылки) и `RedisService` (TTL, Pydantic).
- `DBEngineHolder` / `DBSessionMaker`, паттерн репозитория с `create_table`.
- Иерархия роутеров `project → dataset → image → coco`.
- Базовая схема данных `User → Project → (ProjectLabel | Dataset → Markup → S3File)`.
- Тип задачи проекта (`MLTask`) и модель классов (`ProjectLabel`) с описанной
семантикой членства файлов и мерджа датасетов.
- Enum'ы предметной области: `MLTask`, `UserRole`, `ContentType`.
- Поля `S3FileModel` под универсальное хранилище: `s3_link`, `s3_posix`, `s3_key`,
  `s3_bucket`, `content_type`, `user_id` (владелец).
- Конфиг окружения с валидацией.

**Реализовано (контур пользователей):**

- Все 6 таблиц с `PRIMARY KEY`, `FOREIGN KEY (ON DELETE CASCADE)`,
  `UNIQUE`/`CHECK`‑ограничениями, индексами и `sa.Enum`‑типами.
- Полная цепочка DI и инициализации; приложение стартует и создаёт схему.
- Аутентификация HTTP Basic, хэширование `bcrypt`, `require_role`.
- API пользователя: регистрация, аутентификация, `/me`, список (админ), удаление.
- Консольное создание администратора.

**Реализовано (контур проектов, датасетов и разметки):**

- CRUD проектов с выбором `MLTask`; `project_type` не принимается на изменение.
- CRUD классов проекта: автоподбор свободного `label_index`, цвет `label_color`,
  лимит `MAX_PROJECT_LABELS = 80` и уникальность имени/индекса.
- CRUD датасетов внутри проекта, `last_edit_time` обновляется при изменении
  состава или разметки.
- Загрузка изображений: `VersityGWClient.upload_bytes` → `S3FileModel` → пустой `Markup`
  в одной транзакции, ключи вида `{user_id}/{project_id}/{dataset_id}/{uuid}.ext`,
  наружу отдаётся `s3_link`.
- Чтение и полная замена разметки COCO с проверкой `category_id` по
  `ProjectLabel.label_index` и по типу задачи проекта (`bbox` для `DET`,
  `segmentation` для `SEG`).
- Транзакционное удаление файла из датасета и очистка осиротевших объектов при
  каскадах — по правилам 6.3.
- Все репозитории наполнены CRUD‑методами, работающими через DTO.
- Централизованная обработка ошибок: единая форма ответа и коды HTTP.

### Что осталось сделать

1. **Шаринг** проектов и датасетов (раздел 7.2) — требует механизма копирования.
2. **Мердж датасетов** в рамках одного проекта: новый `Markup` на тот же
   `S3FileModel` (инфраструктура для этого уже готова).
3. **Экспорт полного COCO‑датасета**: сборка `images` / `annotations` /
   `categories` из `S3FileModel`, `Markup` и `ProjectLabel`.
4. **Второй этап**: квантование, экспорт моделей под NPU (`ContentType.MODEL`),
   верификация почты. Обучение и учёт `available_tokens` реализованы как MVP —
   см. раздел 11 и список известных ограничений в 11.9.

Известные мелочи, не влияющие на текущий контур:

- Ссылки на изображения и аватары — неподписанные (`get_public_url`): бакету
  `S3_DEFAULT_BUCKET` нужна политика публичного чтения. Ссылки на модели
  подписываются при каждой выдаче.
- `RedisService.__get` ссылается на несуществующий `ModelLoadingException`
  (сработает только при использовании кэша).
- Секреты S3 лежат дефолтами в `env_container.py` — перед публикацией репозитория
  вынести в `.env`/секрет‑хранилище.
- Администратор может удалить сам себя: если он в системе один, ролевые
  эндпоинты станут недоступны до повторного запуска `scripts/create_superuser.py`.
- Размер загружаемого изображения ограничен 50 МБ (`MAX_UPLOAD_BYTES`), файл
  читается в память целиком — для больших объёмов понадобится потоковая загрузка.

> Осознанные решения (не считаются пробелами): ручное создание таблиц вместо
> Alembic; отсутствие префикса версии API — оба по разделу 0.

### Вывод

Контуры пользователей, проектов, датасетов и разметки закрыты: схема БД создана
со всеми ключами и ограничениями, приложение запускается по описанной хронологии,
изображения загружаются в VersityGW и корректно удаляются оттуда
вместе с потерявшими ссылку записями, разметка COCO валидируется по классам и
типу задачи проекта. Следующие шаги — шаринг, мердж датасетов и экспорт COCO.

---

## 11. Контур обучения моделей и биллинг токенов (MVP)

### 11.1. Концепция и потоки данных

Обучение выполняется **внешним сервисом обучения** `stp-trainer` (см. его
`ARCHITECTURE.md`; мокап `test/training_mock.py` оставлен для проверки без GPU);
`stp-backend` его оркестрирует, ведёт биллинг и хранит результаты обучения
(`DetectionModel`). Файлы через брокер не передаются: датасеты и модели лежат
на общем с VersityGW POSIX-диске. Три независимых канала связи:

```
  POST .../model/cost  — узнать стоимость (без списания)
  POST .../model       — списать стоимость целиком, запомнить её в tokens_spent,
                         создать модель и опубликовать задачу
                     Kafka: training-tasks
основной сервис ────────────────────────────────▶ сервис обучения
      │                                                   │
      │           Kafka: training-feedback                │
      │◀──────────────────────────────────────────────────┘
      │           (после каждых 5 эпох: чекпоинт + ресурсы)
      │
      │ зафиксировать этап в DetectionModel (чекпоинт, статус, метрики, epochs_done)
      │ если status = FAILED — вернуть tokens_spent на баланс и обнулить поле
      ▼
                HTTP: GET /service/.../gate?last_stage=N
основной сервис ◀──────────────────────────────── сервис обучения
      │           { status, balance, action }             (перед КАЖДЫМ следующим этапом)
      ▼
  CONTINUE — следующие 5 эпох (баланс и учёт этапа не проверяются)
  STOP     — задача завершена (пользователем/системно/ошибкой) → убрать из очереди
```

Задачи и чекпоинты — событийно (Kafka: низкая частота, устойчивость к
недоступности сторон); проверка «можно ли продолжать» — синхронно (HTTP: редкий
запрос раз в этап, для него очередь избыточна). Обоснование и разбор вариантов —
в истории проектирования этого контура; здесь фиксируется итоговая реализация.

### 11.2. Новые компоненты и клиенты

| Файл | Класс/сущность | Роль |
|---|---|---|
| `app_core/app_components/consumer_cmp.py` | `QueueConsumerComponent` | Демон‑супервайзер: владеет ТОЛЬКО циклом (пауза при пустой очереди, backoff при ошибке, корректная остановка). Единица работы (`ConsumerUnit = Callable[[], bool]`) приходит снаружи — `True` (обработано, пробуем следующее сразу), `False` (пусто, пауза `empty_delay_sec=1.0с`), исключение (backoff `error_backoff_sec=3.0с`). Синхронная единица уводится в `run_in_executor`, чтобы не морозить event loop FastAPI. Запускается оркестратором (`SystemStateBaseApp`, раздел 5), а не самим FastAPI. |
| `clients/kafka_client.py` | `KafkaClient.consume_message(topic, group_id)` | Новый метод поверх существующего клиента. В отличие от `read_message` (разовое чтение с `earliest`, без `group_id`, не годится для потокового потребления — офсет не продвигается), создаёт **долгоживущий групповой консьюмер** (`enable_auto_commit=True`) и кэширует его по ключу `group_id::topic`. Создание консьюмера и опрос разделены: таймаут пустой очереди возвращает `TopicEmptyException`, **не пересоздавая соединение** (иначе зависший `start()` ломает все следующие попытки — реальный баг, найденный и исправленный при проверке на сервере). |
| `clients/redis_client.py` | `RedisClient.register_processed(key, ttl_seconds)` | Атомарная дедупликация `SET key 1 NX EX ttl`: `True` — сообщение новое (обрабатываем), `False` — дубль (пропускаем). При недоступном Redis возвращает `True` (не теряем сообщение ценой возможного повтора — сознательный выбор в пользу at‑least‑once). |
| `db/models/detection_model.py` | `DetectionModel` | Единая сущность «модель = задача обучения» на весь прогон (не на этап); `id` — `task_id` очередей и шлюза. Владелец (`user_id`), датасет (`dataset_id`), параметры запуска (`model_type`, `train_type`, `train_mode`, `train_params`), статус для шлюза, `epochs_done`/`epochs_target`, `tokens_spent` (сколько списано при запуске; `0` после возврата), метрики последнего этапа и их история по этапам. Файл весов — ссылка на `S3FileModel` (`content_type = MODEL`, бакет моделей). См. таблицу в разделе 6. |
| `db/repos/detection_model_repo.py` | `DetectionModelRepo`, `release_models_storage` | `create_model` (статус `QUEUED`, `tokens_spent` — списанная стоимость), `get_by_id`, `get_by_id_in_dataset`, `list_by_dataset`, `list_by_user`, `set_status`, `apply_stage` (в одной транзакции: регистрирует/обновляет `S3FileModel` чекпоинта по ключу, заменяет метрики, дописывает историю, продвигает `epochs_done`; терминальный статус фидбэком не перетирается), `refund_tokens` (блокирует строку модели и владельца, возвращает `tokens_spent` на баланс и обнуляет поле; повторный вызов возвращает `0`). `release_models_storage(ses, models)` — общий помощник каскадных удалений: удаляет записи файлов весов и возвращает ссылки на объекты для удаления из S3, включая префикс прогона `{model_id}/`. `create_table()` перед созданием таблицы мигрирует старую схему, один раз заполняет `epochs_target = NULL` рекомендованными эпохами пресета режима и ставит колонке NOT NULL, затем добавляет недостающие колонки, в том числе `tokens_spent` (см. ниже). |
| `db/repos/markup_repo.py` | `MarkupRepo.list_training_items`, `get_dataset_size` | `list_training_items` разворачивает датасет в состав для сервиса обучения: `{path, markup, markup_type}` (путь = `S3FileModel.s3_key` в `S3_DEFAULT_BUCKET`, разметка = `MarkupModel.labels_json`, часть выборки = `MarkupModel.markup_type`). `get_dataset_size` — число строк разметки датасета; на него умножается стоимость. |
| `clients/versitygw_client.py` | `VersityGWClient` | S3-операции (upload/download/delete/list), POSIX-путь объекта, presigned HTTPS-ссылки; `resolve_object` восстанавливает `(bucket, key)` чекпоинта по POSIX-пути или path-style ссылке из обратной очереди; `delete_prefix` удаляет все объекты под префиксом пачками по 1000 (пустой префикс запрещён). |
| `dto/s3_file_dto.py` | `S3ObjectRefDTO` | Ссылка на объект к удалению после коммита: `bucket` (явный) или выбор по `content_type` (`MODEL` → бакет моделей, иначе — бакет изображений), `is_prefix=True` — удалить всё под ключом‑префиксом. |
| `db/repos/user_repo.py` | `get_balance`, `increase_balance`, `charge_tokens` | Баланс токенов. `charge_tokens` блокирует строку пользователя (`SELECT … FOR UPDATE`) до конца транзакции и списывает `cost` целиком, только если `available_tokens >= cost`. Иначе баланс не меняется. Возвращает `(новый_остаток, хватило_ли)` или `None`, если пользователя нет. |
| `dto/training_dto.py` | DTO обеих очередей, шлюза и статуса | `TrainingTaskMessageDTO`/`DatasetItemDTO` (прямая очередь), `TrainingFeedbackMessageDTO`/`ResourceUsageDTO`/`CheckpointDTO` (обратная очередь), `TrainingStartDTO` (тело запуска), `DetectionModelDTO` (внутренний, с POSIX и ключом), `TrainingModelPublicDTO` (наружу, без POSIX), `GateAction`/`TaskGateResponseDTO` (шлюз), `UserTrainingStatusDTO` (WebSocket). |
| `clients/diskcache_client.py`, `services/diskcache_service.py` | `DiskcacheClient`, `DiskcacheService` | Локальное хранилище мультипликаторов (`diskcache.Index`, каталог `DISKCACHE_DIR`). Сервис читает их по ключам `model_multiplicator`, `mode_multiplicator`, `epoch_multiplicator`, `samples_multiplicator`, `tokens_multiplicator`. Если ключа нет, при старте записывается значение из `tools/billing_preset.py`. Уже записанное значение старт не перезаписывает. |
| `services/data_service.py` | `get_tokens_coast`, `pay_tokens` | Расчёт и списание стоимости одного обучения — см. 11.4. |
| `services/training_service.py` | `TrainingService` | Композиция `KafkaClient` + `RedisClient` + `VersityGWClient` + `DetectionModelRepo` + `MarkupRepo` + `UserRepo` + `ProjectRepo` + `DatasetRepo` + `DataService`; очереди, шлюз и пользовательский API моделей — см. 11.3. Стоимость не считает сам: вызывает `DataService`. |
| `api/model_router.py` | `model_router` | Пользовательский API запуска/списка моделей: `/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model` — см. 11.5. |
| `api/service_router.py` | `service_router` (`/service`) | Служебный HTTP‑API для сервиса обучения — см. 11.5. |
| `tools/billing_preset.py` | пресет цены | Стартовые мультипликаторы стоимости. |
| `tools/train_mode_preset.py` | `TrainModeInfo`, `TrainPreset` | Три отдельные сущности: режим (`TrainingMode` + описание), число эпох (обязательное поле запуска) и базовый пресет «режим + рекомендованное число эпох» (`quick_probe` — 5, `frozen_backbone` — 10, `full_finetune` — 20). Пресет — только подсказка для фронта (`GET .../model/train-presets`); эпохи в запуск не подставляет. `freeze` режима применяет сервис обучения, бэкенд его не хранит. |
| `tools/model_type.py`, `tools/training_status.py` | `ModelType`, `TrainingStatus` | `ModelType` пока только `YOLOV5_S = 'YOLOv5-s'`. `TrainingStatus`: `QUEUED → RUNNING → COMPLETED / FAILED / STOPPED_BY_USER`. `WAITING_TOKENS` остаётся в enum от прежней поэтапной оплаты; шлюз его больше не ставит. |
| `api/status_ws_router.py` | `status_ws_router` | WebSocket `/user/status` — см. 11.6. |

**Миграция со схемы «задача + модель».** Раньше задача обучения жила в
`training_task_model` (со связкой `training_task_dataset`), а `detection_model`
ссылалась на неё через `training_task_id`. `DetectionModelRepo.create_table()`
выполняет переход один раз, если в `detection_model` ещё есть колонка
`training_task_id`: добавляет `user_id`/`train_params`, переносит их из задачи и
делает `id` модели равным `id` задачи (так `task_id`, уже известный сервису
обучения, продолжает работать в шлюзе), удаляет модели без задачи, ставит
`NOT NULL`, внешний ключ и индекс на `user_id` и удаляет `training_task_id`.
Старые таблицы `training_task_model` и `training_task_dataset` не удаляются и
больше не используются — их можно удалить вручную после проверки миграции.
Задачи прежнего мокапа, у которых не было строки в `detection_model`, не переносятся.

### 11.3. Методы `TrainingService`

| Метод | Вызывается из | Что делает |
|---|---|---|
| `on_startup_initialization()` | `init_services()` | Идемпотентно создаёт топики `training-tasks` и `training-feedback` (`KafkaClient.create_topic`, ловит `TopicAlreadyCreatedException`). Недоступность Kafka не блокирует старт приложения — только логирует предупреждение. |
| `get_training_cost(...)` | `POST .../model/cost` | Та же проверка владения, что у запуска. Вызывает `DataService.get_tokens_coast` и возвращает стоимость, ничего не списывая. Пустой датасет — ошибка валидации (`422`). |
| `start_training(current_user, user_id, project_id, dataset_id, start_dto)` | `POST .../dataset/{dataset_id}/model` | 1) Проверяет вложенность пути (`user_id` = владелец проекта, датасет принадлежит проекту) и доступ (владелец или администратор); 2) `MarkupRepo.list_training_items(dataset_id)` — состав датасета `{path, markup, markup_type}`; 3) `DataService.pay_tokens` — списывает стоимость целиком; если токенов не хватает, модель не создаётся (`402`); 4) `DetectionModelRepo.create_model` — модель со статусом `QUEUED` и `tokens_spent = bill` (если запись не удалась, сумма возвращается на баланс); 5) публикует `TrainingTaskMessageDTO` (`task_id = model.id, model, train_type, train_mode, epochs, dataset, train_params`) в `training-tasks`. При сбое публикации модель помечается `FAILED`, `refund_tokens` возвращает стоимость, клиент получает ошибку. Наружу — `TrainingModelPublicDTO` (без POSIX, с `tokens_spent`). Тело: `{model, train_type, train_mode, epochs, train_params}`. |
| `list_models(...)` | `GET .../dataset/{dataset_id}/model` | Список моделей датасета (`DetectionModel`). POSIX скрыт. |
| `get_model(..., model_id)` | `GET .../dataset/{dataset_id}/model/{model_id}` | Одна модель этого датасета; иначе `404`. Отдаются метрики, история метрик, статус, эпохи и свежая presigned-ссылка на `.pt` (`S3_LINK_TTL_SEC`). |
| `consume_feedback_once()` | единица работы `QueueConsumerComponent` (демон) | **Одна итерация** обработки обратной очереди: `KafkaClient.consume_message` → `TopicEmptyException` даёт `False` (демон засыпает); при успехе — парсинг `TrainingFeedbackMessageDTO` (битое сообщение логируется и съедается, `True`, без падения демона); `DetectionModelRepo.apply_stage` одной транзакцией, и только после этого дедуп `training:feedback:{task_id}:{stage_index}` в Redis. Если этап уже есть в БД (`epochs_done` или терминальный `FAILED`), повтор пропускается. Токены за этап не списываются. Если после применения статус модели — `FAILED`, вызывается `refund_tokens` (повторное событие ничего не начислит: поле уже `0`). Фидбэк по неизвестной (удалённой) модели логируется и съедается. Возвращает `True`/`False` по контракту `ConsumerUnit` (11.2). |
| `evaluate_gate(task_id, last_stage)` | `GET /service/.../gate` | Терминальный статус (`COMPLETED`/`FAILED`/`STOPPED_BY_USER`) → `STOP`. Модель удалена вместе с датасетом → `STOPPED_BY_USER` и `STOP` (а не `404`, который сервис обучения трактует как «подождать»). Иначе → `CONTINUE`. `last_stage` принимается, но на решение не влияет. Баланс в ответе отдаётся, но решение по нему не принимается. |
| `stop_task(task_id)` | `POST /service/.../stop` | Ставит модели `STOPPED_BY_USER` (уже завершённая возвращается как есть). Следующий вызов `evaluate_gate` вернёт `STOP`. Фидбэк этапа, пришедший после остановки, сохраняет метрики и чекпоинт, но статус не перетирает. |
| `get_user_status(user_id)` | WebSocket `/user/status` | Баланс (`UserRepo.get_balance`, `0` при отсутствии пользователя) + модели пользователя со статусами и метриками (`models`); пустой список, если обучений нет. |

### 11.4. Расчёт стоимости и списание токенов

Стоимость считается **до запуска** по настройкам, которые выбрал пользователь,
и списывается **одним платежом** в `start_training`. Обратная очередь по-прежнему
несёт `gpu_seconds` и `vram_mb`, но в цене они не участвуют: за этап токены
не списываются.

`DataService.get_tokens_coast(dataset_id, training_task)`:

```
bill = round(
    tokens × model × mode
    × (samples × dataset_size)
    × (epoch × epochs)
)
```

- `dataset_size` — `MarkupRepo.get_dataset_size`: число изображений датасета
  (строк `Markup`). Пустой датасет — `ValidationException` (`422`), списания нет.
- `epochs` — обязательное поле запроса. От режима не зависит: режим влияет на
  цену только множителем `mode`.
- Множители читает `DiskcacheService`. Если ключа в каталоге `DISKCACHE_DIR`
  ещё нет, старт записывает значение из `tools/billing_preset.py` и больше его
  не перезаписывает. Стартовые значения пресета:

| Множитель | Ключ diskcache | Старт |
|---|---|---|
| `tokens` | `tokens_multiplicator` | `100` |
| `model` | `model_multiplicator` | `YOLOv5-s → 1.0` |
| `mode` | `mode_multiplicator` | `quick_probe → 0.5`, `frozen_backbone → 1.0`, `full_finetune → 2.0` |
| `samples` | `samples_multiplicator` | `0.05` |
| `epoch` | `epoch_multiplicator` | `0.3` |

`DataService.pay_tokens` считает эту сумму и вызывает `UserRepo.charge_tokens`.
Списание целиком и только при достаточном балансе; строка пользователя
блокируется до конца транзакции, поэтому два одновременных запуска не теряют
обновление. Нехватка токенов не меняет баланс: `pay_tokens` возвращает
`success=false`, а `start_training` поднимает `PaymentRequiredException` (`402`).
Списанная сумма записывается в `DetectionModel.tokens_spent`.

**Возврат** — `DetectionModelRepo.refund_tokens`: блокирует модель и владельца,
прибавляет `tokens_spent` к балансу и обнуляет поле. Повторный вызов безопасен.
Возврат происходит, если:

- модель не удалось записать после успешного списания (сумма возвращается через
  `increase_balance`, строки модели ещё нет);
- задачу не удалось опубликовать в `training-tasks` (модель остаётся `FAILED`);
- из обратной очереди пришёл статус `FAILED`.

`STOPPED_BY_USER` и успешное `COMPLETED` стоимость не возвращают.

- **Баланс — Integer в Postgres** (`UserModel.available_tokens`,
  `CheckConstraint(available_tokens >= 0)`, default **1000** при регистрации).
  Источник истины — Postgres.
- ⚠️ **Операционный нюанс:** смена `default` в ORM‑модели не меняет
  `DEFAULT` уже существующей колонки в базе — `BaseRepo.create_table()` только
  добавляет отсутствующие колонки, но не переопределяет их. На окружениях,
  где `available_tokens` уже существовала с прежним
  дефолтом, потребуется ручной `ALTER TABLE user_model ALTER COLUMN
  available_tokens SET DEFAULT 1000` (выполнено при развёртывании на сервере).
  Колонка `tokens_spent` у уже существующей `detection_model` добавляется тем
  же `create_table()` (`INTEGER NOT NULL DEFAULT 0`).

### 11.5. HTTP API обучения: пользовательский и служебный

**Пользовательский API** (`src/api/model_router.py`, Basic, владелец или администратор).
Роутер вложен в `user_router` с префиксом
`/{user_id}/project/{project_id}/dataset/{dataset_id}`:

- `POST /user/{user_id}/project/{project_id}/dataset/{dataset_id}/model/cost`
  — стоимость при выбранных настройках, без списания. Тело то же, что у запуска
  (`TrainingStartDTO`). Ответ `TokenBillingResponseDTO`: `{billing: {bill}}`.
- `POST /user/{user_id}/project/{project_id}/dataset/{dataset_id}/model`
  — запуск обучения. Тело `TrainingStartDTO`:
  `{ "model": "YOLOv5-s", "train_type": "sft", "train_mode": "frozen_backbone", "epochs": 10, "train_params": {} }`
  (`train_type` по умолчанию `sft`, `train_mode` — `frozen_backbone`; `epochs`
  обязателен, `> 0`, всегда уходит в `training-tasks`).
  `dataset_id` берётся из URL. Стоимость списывается сразу. Ответ `201` +
  `TrainingModelPublicDTO` (POSIX не отдаётся, есть `tokens_spent`).
  `402` — токенов меньше, чем `bill`; баланс при этом не меняется.
- `GET .../model/train-presets` — режимы и базовые пресеты:
  `{modes: [{mode, description}], presets: [{mode, epochs}]}`. Фронт может
  подставить `epochs` пресета в форму, но в запуск передаёт режим и эпохи явно.
- `GET .../model` — список моделей по датасету.
- `GET .../model/{model_id}` — конкретная модель и результаты (`status`, `epochs_done`,
  `epochs_target`, `tokens_spent`, `metrics`, `metrics_history`, `s3_link`, параметры запуска).
  `id` модели — это и `task_id` в очередях и служебном API.
  Данные обновляются после каждого этапа. POSIX-путь и ключ файла хранятся в
  `S3FileModel`, но в API не сериализуются.

Несогласованный путь (проект не принадлежит `user_id`, датасет не принадлежит проекту,
модель не связана с датасетом) → `404`. Чужой ресурс → `403`. Пустой датасет
на `/model/cost` и на запуске → `422`. Нехватка токенов на запуске → `402`.

**Служебный API** (`src/api/service_router.py`) — для сервиса обучения, вызывается
по схеме «спроси перед следующим этапом»:

- `GET /service/training/tasks/{task_id}/gate?last_stage=N` → `TaskGateResponseDTO`
  (`task_id, status, balance, action`).
- `POST /service/training/tasks/{task_id}/stop` → `TrainingModelResponseDTO`
  (`{model: TrainingModelPublicDTO}`).

`task_id` в путях — `id` модели (`DetectionModel.id`).

`user_router` дополнен mock‑эндпоинтом для тестирования биллинга без реальной
оплаты: `POST /user/{user_id}/increaze_balance {"amount": N}` →
`BalanceResponseDTO {user_id, balance}`.

**Служебные `/service/*` и mock-пополнение баланса сейчас открыты без строгой
авторизации** (`TODO` в коде рядом с обработчиками) — это осознанный компромисс
этой итерации; закрывается отдельной задачей (сервис‑токен для `/service`,
роль/подпись для пополнения баланса). Пользовательский `/user/.../model`
закрыт HTTP Basic, как остальной API.

### 11.6. WebSocket `/user/status`

`status_ws_router` (`src/api/status_ws_router.py`) — единственное в проекте
WebSocket‑соединение. В отличие от `/service` и mock‑пополнения баланса, оно
закрыто. Браузерный `WebSocket` не умеет ставить заголовок `Authorization`,
поэтому для фронта есть отдельный ticket:

1. `GET /user/ws-ticket` с HTTP Basic (`DataService.issue_ws_ticket`) →
   `{ticket, expires_in}`. Ticket случайный, живёт `WS_TICKET_TTL_SEC = 60`
   секунд и хранится в Redis (`ws-ticket:<ticket>` → `user_id`).
2. Handshake `ws://<host>/user/status?ticket=<ticket>`. Сервер атомарно
   забирает ключ (`GETDEL`): второй раз тот же ticket не подойдёт. Истёкший
   или чужой ticket → закрытие кодом **1008** до `accept()`. Новый сокет —
   новый `GET /user/ws-ticket`.
3. Если параметра `ticket` нет, остаётся прежний путь: заголовок
   `Authorization: Basic ...` (`base64` → `login:password`, пароль может
   содержать `:`), проверка тем же `DataService.authenticate_user`.
   Неверный `ticket` на Basic не откатывается.

Redis для выдачи ticket обязателен: если он недоступен, `GET /user/ws-ticket`
отвечает **502**, а handshake по ticket закрывается **1008**.

- Неверные/отсутствующие учётные данные → закрытие соединения кодом **1008**
  (Policy Violation) до `accept()`.
- После подключения каждые `PUSH_INTERVAL_SEC = 2.0` секунды сервер шлёт снимок
  `UserTrainingStatusDTO` **только по своему пользователю** (id из ticket или
  Basic, не произвольный id из query): `{user_id, balance, models}`, где `models` —
  модели пользователя со статусом обучения и метриками (пустой список, если
  обучений нет). Отдельного поля `tasks` больше нет: статус — поле модели.

### 11.7. Демон и мокап сервиса обучения

- **Демон** (`QueueConsumerComponent`, 11.2) конфигурируется в `depends.py` с
  единственной единицей работы `('training-feedback',
  training_service.consume_feedback_once)` и запускается оркестратором
  `SystemStateBaseApp` рядом с uvicorn (раздел 5) — не через события FastAPI:
  реальная точка входа `main.py` идёт через оркестратор, поэтому это единственное
  место, где демон гарантированно стартует и корректно останавливается.
- **Мокап** (`test/training_mock.py`, запуск `python3 -m test.training_mock`)
  эмулирует внешний сервис обучения на этот MVP:
  - читает `training-tasks` через `KafkaClient.consume_message(topic,
    group_id='training-mock')`;
  - на задачу отвечает этапами по `STAGE_EPOCHS = 5` эпох; ресурсы — простые
    константы (`GPU_SEC_PER_EPOCH = 12.0`, `VRAM_MB = 8192.0`), намеренно не
    усложнялись в этой итерации;
  - **перед каждым этапом** опрашивает HTTP‑шлюз (`gate_check`, `urllib`,
    без внешних зависимостей) с текущим `last_stage`; `STOP` — прерывает цикл,
    `WAIT` — пауза `GATE_RETRY_SEC = 3.0`с и повтор, `CONTINUE` — выполняет этап
    и публикует `TrainingFeedbackMessageDTO` в `training-feedback`.

### 11.8. Типовой сценарий (сквозной прогон)

1. `POST .../model/cost` с тем же телом, что и запуск, показывает `bill` и
   баланс не меняет.
2. `POST /user/{user_id}/project/{project_id}/dataset/{dataset_id}/model`
   (`TrainingService.start_training`) списывает `bill`, создаёт модель (`QUEUED`,
   `tokens_spent = bill`) и публикует задачу с `task_id = model.id`. Если
   токенов меньше `bill`, ответ `402`, модель не создаётся.
3. Мокап читает задачу, перед первым этапом опрашивает шлюз — задача активна →
   `CONTINUE`, обучение стартует. Нулевой баланс шлюз не останавливает.
4. Мокап отрабатывает 5 эпох, публикует `TrainingFeedbackMessageDTO`
   (`stage_index=5, status=RUNNING`).
5. Демон обрабатывает сообщение и фиксирует чекпоинт/метрики/статус/`epochs_done`.
   Баланс на этом шаге не меняется.
6. Мокап опрашивает шлюз с `last_stage=5`: пока статус не терминальный —
   `CONTINUE`. Статус `WAITING_TOKENS` не выставляется.
7. На последнем этапе фидбек приходит со `status=COMPLETED` → шлюз следующим
   ответом вернёт `STOP`, списанные токены остаются потраченными. Фидбек
   `FAILED` возвращает `tokens_spent` на баланс. Досрочный `stop_task` ставит
   `STOPPED_BY_USER` (шлюз тоже вернёт `STOP`) и стоимость не возвращает.
8. `WS /user/status?ticket=` (ticket с `GET /user/ws-ticket`) в любой момент
   отдаёт актуальные баланс и статусы моделей владельцу. Клиент с заголовком
   `Authorization` может открыть тот же сокет без ticket.
9. Удаление датасета (или проекта, пользователя) удаляет его модели, записи
   файлов весов и весь прогон `{model_id}/run/...` в бакете моделей; если
   сервис обучения ещё работает, следующий опрос шлюза вернёт `STOP`.

### 11.9. Известные ограничения этой итерации (осознанно, не забыто)

- **`/service/*` и `/user/{id}/increaze_balance` без строгой авторизации** —
  помечено `TODO` в коде; для продакшена нужен сервис‑токен/подпись.
- **Цена не зависит от фактических ресурсов этапа.** `gpu_seconds` и `vram_mb`
  по-прежнему приходят в обратной очереди и пишутся в лог, но стоимость
  фиксируется до запуска. Смена множителей в `billing_preset.py` не обновляет
  значения, уже лежащие в `DISKCACHE_DIR`: чтобы применить новый пресет, каталог
  нужно очистить (или поменять ключи вручную).
- **Остановка пользователем не возвращает токены.** Возврат есть только у
  несостоявшегося запуска и у статуса `FAILED`.
- **`enable_auto_commit=True`** в `KafkaClient.consume_message` — простой и
  рабочий выбор для MVP, но при падении процесса между чтением и обработкой
  сообщение может быть потеряно (at‑most‑once в этом узком окне); дедуп в Redis
  защищает от **дублей**, но не от этого случая. Переход на ручной commit после
  успешной обработки — следующий шаг, если понадобятся более строгие гарантии.
- **Мокап — заглушка**, не настоящий сервис обучения: ресурсы — константы,
  датасет не используется по факту (только передаётся в сообщении).
- **`API_RELOAD` недоступен** при запуске через оркестратор (раздел 5) — плата
  за то, что демон обратной очереди гарантированно живёт в одном процессе с
  uvicorn.