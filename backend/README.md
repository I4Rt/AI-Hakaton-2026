# PostgreSQL

Модели в `src/db/models/` описывают пять таблиц PostgreSQL 17. При старте приложения `init_storage()` создаёт схему в одной транзакции. Для отдельной инициализации схемы выполните из `backend`:

```powershell
python -m pip install -r requirements.txt
python -c "from src.depends import init_storage; init_storage()"
```

Для подключения backend читает из `.env` или окружения параметры `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER` и `DB_PASS`.

## Тестовый сервер

На `mine.cringes.ru` контейнер `ai-hakaton-postgres17` хранит данные в томе `ai-hakaton-postgres17-data`. Порт PostgreSQL опубликован на `127.0.0.1:16649` сервера. Для подключения с Windows откройте туннель:

```powershell
ssh -N -p 6649 -i "$env:USERPROFILE/.ssh/hserv" -o IdentitiesOnly=yes -o ExitOnForwardFailure=yes -L 127.0.0.1:6649:127.0.0.1:16649 root@mine.cringes.ru
```

В настройках backend используйте `DB_HOST=127.0.0.1`, `DB_PORT=6649`, `DB_NAME=ai_hakaton` и `DB_USER=ai_hakaton`. Пароль тестовой БД находится в локальном `.env` и исключён из Git.

## Деплой backend на mine.cringes.ru

Из корня репозитория запустите в PowerShell:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\backend\deploy\deploy.ps1
```

Скрипт загружает исходники и файлы деплоя по SSH, устанавливает зависимости в отдельном виртуальном окружении, запускает тесты и переключает службу `ai-hakaton-backend.service` на новый релиз. При неудачном старте он возвращает предыдущий релиз, если тот есть. При первом запуске сервер создаёт `/etc/ai-hakaton-backend/backend.env` из параметров контейнера `ai-hakaton-postgres17` и генерирует постоянный ключ JWT. Повторный деплой сохраняет серверную конфигурацию.

API слушает `192.168.3.49:8080`. Swagger доступен по адресу `http://192.168.3.49:8080/docs` с сервера и из сети, у которой есть маршрут к этому IP.

На сервере состояние службы показывает `systemctl status ai-hakaton-backend`, журнал — `journalctl -u ai-hakaton-backend -n 100 --no-pager`.

## Данные HESK и вложения

`get_data_service()` из `src.depends` возвращает `DataService`. Метод `import_hesk_ticket(row)` принимает строку исходной таблицы как словарь. Метод `export_hesk_ticket(hesk_id)` восстанавливает имена и JSON-совместимые значения исходных атрибутов. Основные поля записываются в отдельные колонки, остальные ключи, в том числе `custom1`–`custom100`, сохраняются в `hesk_data`. Даты HESK входят в исходные атрибуты, а `created_at` и `updated_at` относятся к записи PostgreSQL.

Идентификаторы `hesk_id` и `trackid` уникальны для одной системы HESK. У заявок, созданных в backend, оба значения могут отсутствовать. При удалении формы её поля удаляются, а заявки сохраняются с `form_id = NULL`. При удалении заявки PostgreSQL удаляет метаданные её вложений. Содержимое объектов остаётся в S3.

## REST API

Запустите `python main.py` из `backend`. Swagger доступен по адресу `http://localhost:8000/docs` при стандартном порте.

| Метод | Путь | Назначение |
| --- | --- | --- |
| POST | `/auth/login` | Принимает `{"username":"admin","password":"admin"}` и устанавливает cookie `access_token` с JWT. |
| GET | `/tickets` | Возвращает все тикеты в `tickets`, начиная с новых. |
| POST | `/tickets/{ticket_id}` | Частично изменяет тикет и возвращает его в `ticket`. Для отметки о выполнении отправьте `{"status":3}`. |
| GET | `/forms` | Возвращает формы в `forms`, включая `fields`, упорядоченные по `position`. |
| POST | `/forms` | Создаёт форму вместе с полями и возвращает её в `form` со статусом HTTP 201. |
| POST | `/forms/{form_id}` | Частично изменяет форму и возвращает её в `form`. |
| GET | `/computers` | Заглушка со списком `computers: []`. |
| POST | `/computers/{computer_id}/info` | Заглушка запроса к Windows-утилите с `available: false` и `info: null`. |

Для защищённых методов отправляйте cookie, полученную при входе. При её отсутствии или истечении срока действия API отвечает HTTP 401. При запросах с другого origin того же сайта укажите адрес фронтенда в `API_CORS_ORIGINS` как JSON-массив, например `["http://localhost:5173"]`, и передавайте `credentials: 'include'` в `fetch`. Cookie использует `HttpOnly` и `SameSite=Strict`. Для HTTPS задайте `JWT_COOKIE_SECURE=true`.

По умолчанию JWT действует 3600 секунд (`JWT_TTL_SECONDS`). Если `JWT_SECRET` отсутствует, приложение генерирует случайный ключ при запуске. Чтобы сессии сохранялись после перезапуска, задайте в `.env` постоянный случайный `JWT_SECRET` длиной от 32 символов.

Пример тела для создания формы:

```json
{
  "name": "Запрос доступа",
  "fields": [{"name": "Система", "description": "Название системы", "position": 0}]
}
```

При редактировании формы отправляйте только нужные свойства. Если в запросе присутствует `fields`, его содержимое становится полным списком полей. Для существующих полей передавайте `id` из ответа API, а для новых опускайте `id`. Передайте `"fields": []`, чтобы удалить все поля.
