from __future__ import annotations

import asyncio
from concurrent.futures import Future, TimeoutError as FutureTimeoutError
from threading import Event, Thread
from typing import Awaitable, Callable, Iterable

from aiokafka import AIOKafkaConsumer
from aiokafka.admin import AIOKafkaAdminClient, NewTopic
from aiokafka.errors import KafkaConnectionError, KafkaError, TopicAlreadyExistsError
from faststream.kafka import KafkaBroker
from faststream.security import SASLPlaintext
from loguru import logger

from .client_protocol import ClientProtocol


class KafkaClient(ClientProtocol):
    class TopicAlreadyCreatedException(Exception):
        pass

    class ServiceUnavailableException(Exception):
        pass

    class MessageCreateException(Exception):
        pass

    class TopicEmptyException(Exception):
        pass

    class __OperationTimeoutError(Exception):
        pass

    __OPERATION_TIMEOUT_SEC = 10
    __READ_TIMEOUT_SEC = 3
    # Ожидание сообщения в групповом консьюмере + запас на (пере)подключение
    # и ребаланс группы. Должен быть больше __READ_TIMEOUT_SEC.
    __CONSUME_TIMEOUT_SEC = 25
    __RECONNECT_ATTEMPTS = 3
    __RECONNECT_BACKOFF_SEC = 1.5

    def __init__(
        self,
        bootstrap_servers: str | Iterable[str],
        client_id: str = "stp-backend-kafka-client",
        username: str = "stp",
        password: str = "Xg11II0QKUyeTkLA1X0D1kA2",
        security_protocol: str = "SASL_PLAINTEXT",
        sasl_mechanism: str = "PLAIN",
    ):
        self.__bootstrap_servers = bootstrap_servers
        self.__client_id = client_id
        self.__username = username
        self.__password = password
        self.__security_protocol = security_protocol
        self.__sasl_mechanism = sasl_mechanism

        self.__broker: KafkaBroker | None = None
        self.__admin: AIOKafkaAdminClient | None = None

        # Долгоживущие групповые консьюмеры для потоковой обработки (ключ: group::topic)
        self.__consumers: dict[str, AIOKafkaConsumer] = {}

        self.__event_loop: asyncio.AbstractEventLoop | None = None
        self.__loop_thread: Thread | None = None
        self.__loop_ready = Event()

    def on_startup_initialization(self) -> None:
        self.__ensure_loop_started()
        try:
            self.__run_async(self.__reconnect_async())
        except Exception as e:
            raise self.ClientUnreachableException(
                f"KafkaClient: init exception - client not available ({e})"
            ) from e
        logger.info("Kafka client is ready.")

    def create_topic(
        self,
        topic: str,
        partitions: int = 1,
        replication_factor: int = 1,
    ) -> None:
        try:
            self.__run_with_reconnect(
                lambda: self.__create_topic_async(
                    topic=topic,
                    partitions=partitions,
                    replication_factor=replication_factor,
                )
            )
        except TopicAlreadyExistsError as e:
            raise self.TopicAlreadyCreatedException(
                f"Topic '{topic}' already created"
            ) from e
        except KafkaConnectionError as e:
            raise self.ServiceUnavailableException(
                f"Kafka service is unavailable while creating topic '{topic}'"
            ) from e
        except KafkaError as e:
            raise self.MessageCreateException(
                f"Unable to create topic '{topic}': {e}"
            ) from e

    def create_message(self, topic: str, message: str | bytes) -> None:
        try:
            self.__run_with_reconnect(
                lambda: self.__create_message_async(topic=topic, message=message)
            )
        except KafkaConnectionError as e:
            raise self.ServiceUnavailableException(
                "Kafka service is unavailable"
            ) from e
        except KafkaError as e:
            raise self.MessageCreateException(
                f"Unable to create message: {e}"
            ) from e
        except Exception as e:
            raise self.MessageCreateException(
                f"Unable to create message: {e}"
            ) from e

    def read_message(self, topic: str) -> str | bytes:
        try:
            return self.__run_with_reconnect(lambda: self.__read_message_async(topic=topic))
        except asyncio.TimeoutError as e:
            raise self.TopicEmptyException(f"Topic '{topic}' is empty") from e
        except KafkaConnectionError as e:
            raise self.ServiceUnavailableException(
                "Kafka service is unavailable"
            ) from e
        except KafkaError as e:
            raise self.MessageCreateException(
                f"Unable to read message from topic '{topic}': {e}"
            ) from e

    def consume_message(self, topic: str, group_id: str) -> str | bytes:
        """Потоковое чтение через групповой консьюмер с фиксацией offset.

        В отличие от `read_message`, использует долгоживущий консьюмер с
        `group_id` и авто-коммитом: offset продвигается, повторный запуск
        продолжает с последнего зафиксированного места.

        Создание консьюмера и чтение разделены: таймаут чтения НЕ сбрасывает
        соединение (иначе зависший `start()` ломает последующие попытки).
        """
        key = f"{group_id}::{topic}"
        if key not in self.__consumers:
            try:
                self.__run_with_reconnect(
                    lambda: self.__ensure_consumer_async(topic=topic, group_id=group_id)
                )
            except (KafkaConnectionError, KafkaError) as e:
                raise self.ServiceUnavailableException(
                    f"Kafka consumer for '{topic}' is unavailable: {e}"
                ) from e

        try:
            return self.__run_async(
                self.__poll_consumer_async(key),
                timeout=self.__CONSUME_TIMEOUT_SEC,
            )
        except self.__OperationTimeoutError as e:
            # Очередь пуста — консьюмер жив, просто переподключаться не нужно.
            raise self.TopicEmptyException(f"Topic '{topic}' is empty") from e
        except asyncio.TimeoutError as e:
            raise self.TopicEmptyException(f"Topic '{topic}' is empty") from e
        except (KafkaConnectionError, KafkaError) as e:
            self.__consumers.pop(key, None)
            raise self.ServiceUnavailableException(
                f"Kafka consumer for '{topic}' failed: {e}"
            ) from e

    def __ensure_loop_started(self) -> None:
        if self.__event_loop is not None and self.__loop_thread is not None:
            return

        self.__loop_thread = Thread(
            target=self.__event_loop_worker,
            name="kafka-client-loop",
            daemon=True,
        )
        self.__loop_thread.start()
        self.__loop_ready.wait(timeout=self.__OPERATION_TIMEOUT_SEC)

        if self.__event_loop is None:
            raise RuntimeError("KafkaClient event loop was not started")

    def __event_loop_worker(self) -> None:
        self.__event_loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.__event_loop)
        self.__loop_ready.set()
        self.__event_loop.run_forever()

    def __run_async(self, coroutine: Awaitable, timeout: float | None = None):
        self.__ensure_loop_started()
        if self.__event_loop is None:
            raise RuntimeError("KafkaClient event loop is not ready")

        future: Future = asyncio.run_coroutine_threadsafe(coroutine, self.__event_loop)
        try:
            return future.result(timeout=timeout or self.__OPERATION_TIMEOUT_SEC)
        except FutureTimeoutError as e:
            future.cancel()
            raise self.__OperationTimeoutError("Kafka operation timeout") from e

    def __run_with_reconnect(self, operation_factory: Callable[[], Awaitable], timeout: float | None = None):
        try:
            return self.__run_async(operation_factory(), timeout=timeout)
        except (KafkaConnectionError, OSError, self.__OperationTimeoutError) as e:
            logger.warning(
                f"Kafka operation failed due to connectivity issue: {e}. "
                "Trying to reconnect..."
            )
            self.__run_async(self.__reconnect_async())
            return self.__run_async(operation_factory())

    async def __reconnect_async(self) -> None:
        await self.__shutdown_clients_async()

        last_error: Exception | None = None
        for attempt in range(1, self.__RECONNECT_ATTEMPTS + 1):
            try:
                await self.__connect_async()
                logger.info("Kafka connection established.")
                return
            except Exception as e:
                last_error = e
                logger.warning(
                    f"Kafka reconnect attempt {attempt}/"
                    f"{self.__RECONNECT_ATTEMPTS} failed: {e}"
                )
                await asyncio.sleep(self.__RECONNECT_BACKOFF_SEC)

        if last_error is not None:
            logger.error(f"Kafka reconnect failed: {last_error}")
            raise last_error

    async def __connect_async(self) -> None:
        broker_security = None
        if (
            self.__security_protocol.upper() == "SASL_PLAINTEXT"
            and self.__sasl_mechanism.upper() == "PLAIN"
        ):
            broker_security = SASLPlaintext(
                username=self.__username,
                password=self.__password,
            )

        broker: KafkaBroker | None = None
        admin: AIOKafkaAdminClient | None = None
        try:
            broker = KafkaBroker(
                bootstrap_servers=self.__bootstrap_servers,
                client_id=self.__client_id,
                security=broker_security,
                enable_idempotence=True, # Check it (Должно работать для передачи исключительно одного сообщения. Так я планирую избавиться от redis проверки на дубликаты)
                acks="all",              # Check it
            )
            await broker.connect()
            await broker.start()

            admin = AIOKafkaAdminClient(
                bootstrap_servers=self.__bootstrap_servers,
                client_id=f"{self.__client_id}-admin",
                security_protocol=self.__security_protocol,
                sasl_mechanism=self.__sasl_mechanism,
                sasl_plain_username=self.__username,
                sasl_plain_password=self.__password,
            )
            await admin.start()
        except Exception:
            if admin is not None:
                await admin.close()
            if broker is not None:
                producer = getattr(broker, "_producer", None)
                if producer is not None:
                    try:
                        await producer.stop()
                    except Exception:
                        pass
                await broker.stop()
            raise

        self.__broker = broker
        self.__admin = admin

    async def __ensure_consumer_async(self, topic: str, group_id: str) -> None:
        key = f"{group_id}::{topic}"
        if key in self.__consumers:
            return
        consumer = await self.__get_or_create_consumer(topic=topic, group_id=group_id)
        self.__consumers[key] = consumer

    async def __poll_consumer_async(self, key: str) -> str | bytes:
        consumer = self.__consumers.get(key)
        if consumer is None:
            raise KafkaConnectionError("Kafka consumer is not initialized")
        record = await asyncio.wait_for(consumer.getone(), timeout=self.__READ_TIMEOUT_SEC)
        return record.value

    async def __get_or_create_consumer(self, topic: str, group_id: str) -> AIOKafkaConsumer:
        key = f"{group_id}::{topic}"
        consumer = self.__consumers.get(key)
        if consumer is not None:
            return consumer

        consumer = AIOKafkaConsumer(
            topic,
            bootstrap_servers=self.__bootstrap_servers,
            client_id=f"{self.__client_id}-{group_id}",
            group_id=group_id,
            enable_auto_commit=True,
            auto_offset_reset="earliest",
            security_protocol=self.__security_protocol,
            sasl_mechanism=self.__sasl_mechanism,
            sasl_plain_username=self.__username,
            sasl_plain_password=self.__password,
        )
        await consumer.start()
        return consumer

    async def __shutdown_clients_async(self) -> None:
        if self.__consumers:
            for key, consumer in list(self.__consumers.items()):
                try:
                    await consumer.stop()
                except Exception as e:
                    logger.warning(f"Kafka consumer '{key}' stop failed: {e}")
            self.__consumers.clear()

        if self.__admin is not None:
            try:
                await self.__admin.close()
            except Exception as e:
                logger.warning(f"Kafka admin close failed: {e}")
            finally:
                self.__admin = None

        if self.__broker is not None:
            try:
                await self.__broker.stop()
            except Exception as e:
                logger.warning(f"Kafka broker stop failed: {e}")
            finally:
                self.__broker = None

    async def __create_topic_async(
        self,
        topic: str,
        partitions: int,
        replication_factor: int,
    ) -> None:
        if self.__admin is None:
            raise KafkaConnectionError("Kafka admin client is not initialized")

        await self.__admin.create_topics(
            [
                NewTopic(
                    name=topic,
                    num_partitions=partitions,
                    replication_factor=replication_factor,
                )
            ]
        )

    async def __create_message_async(self, topic: str, message: str | bytes) -> None:
        if self.__broker is None:
            raise KafkaConnectionError("Kafka broker is not initialized")
        await self.__broker.publish(message=message, topic=topic)

    async def __read_message_async(self, topic: str) -> str | bytes:
        consumer = AIOKafkaConsumer(
            topic,
            bootstrap_servers=self.__bootstrap_servers,
            client_id=f"{self.__client_id}-reader",
            enable_auto_commit=False,
            auto_offset_reset="earliest",
            security_protocol=self.__security_protocol,
            sasl_mechanism=self.__sasl_mechanism,
            sasl_plain_username=self.__username,
            sasl_plain_password=self.__password,
        )
        await consumer.start()

        try:
            record = await asyncio.wait_for(
                consumer.getone(),
                timeout=self.__READ_TIMEOUT_SEC,
            )
            return record.value
        finally:
            await consumer.stop()
