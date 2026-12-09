DTO объявляются на Pydantic. Файл группирует контракты одной зоны (роутер, сервис, клиент).

Ответы API наследуются от `BaseResponseDTO` (`src/dto/api_core_dto.py`): поля `route`, `success`, `context`.

Низкоуровневые DTO клиентов (`S3ObjectDTO`, `S3FileLinksDTO`, `MailBodyDTO`) — контракт клиента, не ответ API. Предметные поля в них не добавляют.
