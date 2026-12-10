"""Сервис данных.

Здесь будут операции с записями: создать, прочитать, изменить, проверить
согласованность. Вызовы модели в этот класс не добавляются.
Пока нет таблиц и репозиториев, сервис только проходит старт и отдаётся
агенту в конструктор.
"""

from loguru import logger

from src.services.service_protocol import ServiceProtocol


class DataService(ServiceProtocol):
    """Композиция репозиториев и клиентов хранилища."""

    def __init__(self):
        self.initialized = False

    def on_startup_initialization(self) -> None:
        """Готовность сервиса. Схема БД создаётся раньше, на шаге init_storage."""
        self.initialized = True
        logger.info('DataService: initialized.')
