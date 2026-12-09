"""Точка входа.

Приложение поднимается через оркестратор `SystemStateBaseApp` (`src/app.py`):
`init()` выполняет инициализацию (БД, клиенты, сервисы, компоненты, роутеры),
`start_app()` запускает uvicorn и фоновые компоненты в одном событийном цикле.

Авто-reload uvicorn в этом режиме не используется: программный запуск сервера
через оркестратор несовместим с reload по import-string.
"""
from src.app import application


if __name__ == '__main__':
    application.init()
    application.start_app()
