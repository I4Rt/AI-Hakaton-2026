"""Фоновый компонент-демон для потребления очередей.

Компонент владеет ТОЛЬКО цикличностью: запуск, паузы, откат при ошибке и
корректная остановка. Про Kafka и про бизнес-логику он не знает — снаружи
приходят «единицы работы» (units).

Контракт единицы работы (`ConsumerUnit`):
- это функция без аргументов, возвращающая bool;
- True  — сообщение обработано (сразу пробуем следующее);
- False — очередь пуста (компонент делает короткую паузу);
- исключение — проблема транспорта/обработки (компонент делает backoff).

Единица работы синхронная (клиенты в проекте блокирующие), поэтому компонент
уводит её в пул потоков через `run_in_executor`, чтобы не заморозить event loop
FastAPI.
"""
from __future__ import annotations

import asyncio
from typing import Callable

from loguru import logger

from .cmp_protocol import ComponentProtocol

ConsumerUnit = Callable[[], bool]


class QueueConsumerComponent(ComponentProtocol):

    class ConsumerAlreadyRunningException(ComponentProtocol.ComponentInitializedException):
        pass

    def __init__(
        self,
        units: list[tuple[str, ConsumerUnit]],
        empty_delay_sec: float = 1.0,
        error_backoff_sec: float = 3.0,
    ):
        self.__units             = units
        self.__empty_delay_sec   = empty_delay_sec
        self.__error_backoff_sec = error_backoff_sec

        self.__stop_event: asyncio.Event | None = None

    def on_startup_initialization(self) -> None:
        # Ничего тяжёлого: реальный запуск — в run() из оркестратора приложения.
        logger.info(
            f'QueueConsumerComponent configured with {len(self.__units)} unit(s): '
            f'{[name for name, _ in self.__units]}'
        )

    # Запуск как корутины из оркестратора (SystemStateBaseApp) наряду с uvicorn.
    async def run(self) -> None:
        if not self.__units:
            return
        self.__stop_event = asyncio.Event()
        await self.__run_all()

    def request_stop(self) -> None:
        if self.__stop_event is not None:
            self.__stop_event.set()

    # --- внутреннее --- #

    async def __run_all(self) -> None:
        # Падение одной единицы не должно ронять остальные.
        await asyncio.gather(
            *[self.__run_unit(name, unit) for name, unit in self.__units],
            return_exceptions=True,
        )

    async def __run_unit(self, name: str, unit: ConsumerUnit) -> None:
        assert self.__stop_event is not None
        loop = asyncio.get_running_loop()
        logger.info(f'Consumer "{name}" started.')

        while not self.__stop_event.is_set():
            try:
                worked = await loop.run_in_executor(None, unit)
            except Exception as e:
                logger.error(f'Consumer "{name}" error: {e}')
                await self.__idle(self.__error_backoff_sec)
                continue

            if not worked:
                await self.__idle(self.__empty_delay_sec)

        logger.info(f'Consumer "{name}" stopped.')

    async def __idle(self, delay: float) -> None:
        """Пауза, которая мгновенно прерывается при запросе остановки."""
        assert self.__stop_event is not None
        try:
            await asyncio.wait_for(self.__stop_event.wait(), timeout=delay)
        except asyncio.TimeoutError:
            pass
