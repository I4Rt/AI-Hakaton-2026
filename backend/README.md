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

Клон репозитория на сервере находится в `/opt/ai-hakaton-backend/repository`. Из каталога `backend` установите зависимости и запустите приложение:

```bash
cd /opt/ai-hakaton-backend/repository/backend
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py
```

Серверный `backend/.env` ссылается на `/etc/ai-hakaton-backend/backend.env`. В нём заданы параметры существующего PostgreSQL на `127.0.0.1:16649` и адрес API.

API слушает `192.168.3.49:8080`. Swagger доступен по адресу `http://192.168.3.49:8080/docs` с сервера и из сети, у которой есть маршрут к этому IP.

Для фонового запуска из каталога `backend` с правами root используйте:

```bash
runuser -u ai-hakaton-backend -- sh -c 'nohup .venv/bin/python main.py </dev/null >>/var/lib/ai-hakaton-backend/backend.log 2>&1 & echo $! >/var/lib/ai-hakaton-backend/backend.pid'
```

Для остановки отправьте процессу `SIGTERM` по PID из `/var/lib/ai-hakaton-backend/backend.pid`. После перезагрузки сервера процесс запускается вручную.

## Данные HESK и вложения

`get_data_service()` из `src.depends` возвращает `DataService`. Метод `import_hesk_ticket(row)` принимает строку исходной таблицы как словарь. Метод `export_hesk_ticket(hesk_id)` восстанавливает имена и JSON-совместимые значения исходных атрибутов. Основные поля записываются в отдельные колонки, остальные ключи, в том числе `custom1`–`custom100`, сохраняются в `hesk_data`. Даты HESK входят в исходные атрибуты, а `created_at` и `updated_at` относятся к записи PostgreSQL.

Идентификаторы `hesk_id` и `trackid` уникальны для одной системы HESK. У заявок, созданных в backend, оба значения могут отсутствовать. При удалении формы её поля удаляются, а заявки сохраняются с `form_id = NULL`. При удалении заявки PostgreSQL удаляет метаданные её вложений. Содержимое объектов остаётся в S3.

## REST API

Запустите `python main.py` из `backend`. Swagger доступен по адресу `http://localhost:8000/docs` при стандартном порте.

| Метод | Путь | Назначение |
| --- | --- | --- |
| POST | `/auth/login` | Принимает `{"username":"admin","password":"admin"}` и устанавливает cookie `access_token` с JWT. |
| GET | `/tickets` | Возвращает все тикеты в `tickets`, начиная с новых. Поля `status`, `priority` и `category` содержат названия из справочников. |
| POST | `/tickets` | Создаёт заявку и возвращает её в `ticket` с кодом 201. При включённой интеграции ставит заявку в очередь отправки в HESK. |
| GET | `/tickets/statuses` | Возвращает справочник статусов в `statuses`. |
| GET | `/tickets/priorities` | Возвращает справочник приоритетов в `priorities`. |
| GET | `/tickets/categories` | Возвращает справочник категорий в `categories`. |
| POST | `/tickets/{ticket_id}` | Частично изменяет тикет и возвращает его в `ticket`. Для отметки о выполнении отправьте `{"status":3}`. |
| DELETE | `/tickets/{ticket_id}` | Удаляет тикет из базы, записи его вложений и заявку из очереди HESK. Уже отправленная заявка остаётся в HESK, файлы вложений остаются в S3. |
| GET | `/forms` | Возвращает формы в `forms` с `name`, `requirements`, `descriptions` и вложенными `fields`, упорядоченными по `position`. Каждый элемент `fields` содержит `title` и `requirements`. |
| POST | `/forms` | Принимает `name` и необязательные `requirements`, `descriptions` и `fields`. Для `requirements` и `descriptions` по умолчанию используется пустая строка. Возвращает созданную форму в `form` со статусом HTTP 201. |
| POST | `/forms/{form_id}` | Частично изменяет `name`, `requirements`, `descriptions` и `fields`. Возвращает обновлённую форму в `form`. |
| DELETE | `/forms/{form_id}` | Удаляет форму и её поля. У связанных тикетов `form_id` становится `null`. |
| GET | `/computers` | Заглушка со списком `computers: []`. |
| POST | `/computers/{computer_id}/info` | Возвращает исходный JSON из `GET http://<ip>:50051/diagnostics?format=compact`. `computer_id` — десятичное представление IPv4, например `3232235777` для `192.168.1.1`. Допустимы сети `10.0.0.0/8`, `172.16.0.0/12` и `192.168.0.0/16`. Некорректный ID даёт `422`, адрес вне этих сетей — `403`, сбой запроса к устройству — `502`. |

Методы DELETE принимают UUID ресурса в пути и возвращают HTTP 200 с `success: true` при удалении. Если ресурс отсутствует, в том числе при повторном удалении, API возвращает HTTP 404. Некорректный UUID даёт HTTP 422.

Каждый справочник возвращает элементы вида `{"id": 3, "name": "Выполнен"}` в порядке возрастания `id`. Для изменения тикета передавайте числовые `id` из справочников. В списке тикетов пустое поле возвращается как `null`, а код без записи в справочнике отображается как `Неизвестно (код)`.

Справочники хранятся в `system_settings` под ключами `ticket_statuses`, `ticket_priorities` и `ticket_categories`. Значение — JSON-объект, где ключи соответствуют числовым кодам, а значения — отображаемым названиям. Инициализация заполняет отсутствующие настройки стандартными статусами и приоритетами HESK и пустым справочником категорий. Категории можно загрузить через `DataService.set_system_setting('ticket_categories', {'4': 'Поддержка'})`, используя реальные коды из HESK. Сохранённые названия применяются при следующем GET-запросе.

Для защищённых методов отправляйте cookie, полученную при входе. При её отсутствии или истечении срока действия API отвечает HTTP 401. При запросах с другого origin того же сайта укажите адрес фронтенда в `API_CORS_ORIGINS` как JSON-массив, например `["http://localhost:5173"]`, и передавайте `credentials: 'include'` в `fetch`. Cookie использует `HttpOnly` и `SameSite=Strict`. Для HTTPS задайте `JWT_COOKIE_SECURE=true`.

По умолчанию JWT действует 3600 секунд (`JWT_TTL_SECONDS`). Если `JWT_SECRET` отсутствует, приложение генерирует случайный ключ при запуске. Чтобы сессии сохранялись после перезапуска, задайте в `.env` постоянный случайный `JWT_SECRET` длиной от 32 символов.

Пример тела для создания формы:

```json
{
  "name": "Запрос доступа",
  "requirements": "Кому и к какой системе нужен доступ",
  "descriptions": "Форма для запроса доступа к рабочей системе",
  "fields": [{"title": "Система", "requirements": "Название системы", "position": 0}]
}
```

При редактировании формы отправляйте только нужные свойства. Если в запросе присутствует `fields`, его содержимое становится полным списком полей. Для существующих полей передавайте `id` из ответа API, а для новых опускайте `id`. Передайте `"fields": []`, чтобы удалить все поля.

### Отправка новых заявок в HESK

При включённой интеграции заявки из REST API и [WebSocket-чата](WS.MD) попадают в очередь доставки. Настройка описана в [инструкции для тестового стенда HESK 3.8.0](deploy/hesk/README.md).
