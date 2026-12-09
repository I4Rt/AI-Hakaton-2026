"""Сервис интеграции обучения.

Композиция: клиенты Kafka / Redis / VersityGW + репозитории моделей, разметки,
пользователей, проектов и датасетов + DataService (биллинг). Единица обучения —
`DetectionModel`: её `id` — это `task_id` очередей и шлюза. Реализует:
- get_training_cost     — стоимость обучения при выбранных настройках;
- start_training        — оплата обучения целиком, модель в БД (QUEUED)
                          и публикация задачи в training-tasks;
- consume_feedback_once — обработка ОДНОГО сообщения обратной очереди
                          (training-feedback): обновление модели (чекпоинт,
                          метрики, статус, эпохи), возврат токенов при FAILED;
                          эту функцию передаём демону;
- evaluate_gate / stop_task — HTTP-шлюз доступности для сервиса обучения;
- list_models / get_model   — пользовательский API моделей.

Защита от дублей обратной очереди — через Redis (TTL из env).
"""
from .service_protocol import ServiceProtocol
from .data_service import DataService

from src.clients.kafka_client import KafkaClient
from src.clients.redis_client import RedisClient
from src.clients.versitygw_client import VersityGWClient
from src.db.repos.detection_model_repo import DetectionModelRepo
from src.db.repos.markup_repo import MarkupRepo
from src.db.repos.user_repo import UserRepo
from src.db.repos.project_repo import ProjectRepo
from src.db.repos.dataset_repo import DatasetRepo
from src.db.repos.conversion_repo import ConversionRepo

from src.dto.conversion_dto import *

from src.dto.s3_file_dto import S3FileLinksDTO
from src.dto.user_dto import UserDTO
from src.dto.conversion_dto import ConversionResultDTO
from src.tools.conversion_mode import ConversionMode, ConversionPlatform
from src.tools.user_role import UserRole

from loguru import logger
from uuid import UUID


class ConversionService(ServiceProtocol):

    def __init__(
        self,
        kafka_client:                       KafkaClient,
        s3_client:                          VersityGWClient,
        model_repo:                         DetectionModelRepo,
        conversion_repo:                    ConversionRepo,
        conversation_topic:                 str,
        conversation_feedback_topic:        str,
    ):
        self.__kafka             = kafka_client
        self.__s3                = s3_client
        self.__model_repo        = model_repo
        self.__conversion_repo   = conversion_repo
        self.__tasks_topic       = conversation_topic
        self.__feedback_topic    = conversation_feedback_topic



    def on_startup_initialization(self) -> None:
        """Идемпотентно создаёт обе очереди. Недоступность Kafka не роняет старт."""
        for topic in (self.__tasks_topic, self.__feedback_topic):
            try:
                self.__kafka.create_topic(topic)
                logger.info(f'TrainingService: topic "{topic}" is ready.')
            except KafkaClient.TopicAlreadyCreatedException:
                logger.info(f'TrainingService: topic "{topic}" already exists.')
            except Exception as e:
                logger.warning(f'TrainingService: topic "{topic}" not ensured ({e}).')

    
    def create_conversation_task(
        self,
        model_id:         UUID,
        current_user:     UserDTO,
        start_dto:        ConversionStartDTO,
    ) -> ConversionModelDTO:
        model = self.__model_repo.get_by_id(
            model_id
        )
        if model is None:
            raise self.ServiceException(f'Model with id {model_id} do not exis')
        if not model.s3_posix:
            raise self.ServiceException(f'Model with id {model_id} has never been trained before')

        conversion = self.__conversion_repo.create_model(
            user_id             = current_user.id,
            model_id            = model_id,
            model_type          = model.model_type,
            conversion_mode     = start_dto.conversion_mode,
            conversion_platform = start_dto.conversion_platform
        )
        message = ConversationQueueTask(
            conversion_id       = conversion.id,
            conversion_mode     = start_dto.conversion_mode,
            conversion_platform = start_dto.conversion_platform,
            model_id            = model_id,
            model_path          = model.s3_posix,
            model_type          = model.model_type,
        )
        try:
            self.__kafka.create_message(
                topic   = self.__tasks_topic,
                message = message.model_dump_json()
            )
        except Exception as e:
            raise self.ServiceException(f'Exception while creating kafka message: {e}')
        return conversion

    def get_conversion(
        self,
        conversion_id: UUID
    ) -> ConversionModelDTO | None:
        return self.__conversion_repo.get_full_by_id(
            conversion_id=conversion_id
        )

    def get_conversion_list_by_model(
            self,
            model_id: UUID
        ) -> list[ConversionModelDTO]:
            return self.__conversion_repo.get_list_of_full_conversion_by_model_id(
                model_id=model_id
            )

    def delete_conversion(
        self,
        conversion_id: UUID
    ) -> bool:
        conversion = self.__conversion_repo.get_full_by_id(
            conversion_id=conversion_id
        )
        if conversion is None:
            return False

        if conversion.s3_key:
            bucket = conversion.s3_bucket or self.__s3.default_bucket
            self.__s3.delete_object(bucket, conversion.s3_key)

        self.__conversion_repo.delete_conversion(conversion_id)
        return True


    # service
    def process_conversion_result(
        self,
        conversion_result_dto: ConversionResultDTO
    )-> ConversionModelDTO:
        conversion_dto = self.__conversion_repo.update_conversion_status(
            conversion_result_dto
        )
        return conversion_dto
