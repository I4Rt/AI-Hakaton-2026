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
from src.db.repos.s3_file_repo import S3FileRepo
from src.db.repos.project_repo import ProjectRepo
from src.db.repos.dataset_repo import DatasetRepo

from src.dto.training_dto import (
    TrainingTaskMessageDTO,
    TrainingFeedbackMessageDTO,
    CheckpointDTO,
    TaskGateResponseDTO,
    GateAction,
    UserTrainingStatusDTO,
    TrainingStartDTO,
    TrainingRestartDTO,
    TrainingContinueDTO,
    TrainingStopDTO,
    DetectionModelDTO,
    TrainingModelPublicDTO,
)
from src.dto.training_gate_dto import TaskStateCheckResponseDTO, TrainingGateRequestDTO
from src.dto.s3_file_dto import S3FileLinksDTO
from src.dto.billing_dto import TokenBillingDTO
from src.dto.user_dto import UserDTO
from src.tools.training_status import TrainingStatus, STATIC_TRAINING_STATUSES
from src.tools.gate_responce_status import GateReportStatus
from src.tools.user_role import UserRole

from loguru import logger
from uuid import UUID, uuid4


class TrainingService(ServiceProtocol):

    def __init__(
        self,
        kafka_client:          KafkaClient,
        redis_client:          RedisClient,
        s3_client:             VersityGWClient,
        detection_model_repo:  DetectionModelRepo,
        markup_repo:           MarkupRepo,
        user_repo:             UserRepo,
        project_repo:          ProjectRepo,
        dataset_repo:          DatasetRepo,
        s3_file_repo:          S3FileRepo,
        data_service:          DataService,
        posix_root:            str,
        tasks_topic:           str,
        feedback_topic:        str,
        feedback_group:        str,
        processed_ttl_sec:     int,
        link_ttl_sec:          int,
    ):
        self.__kafka             = kafka_client
        self.__redis             = redis_client
        self.__s3                = s3_client
        self.__posix_root        = posix_root,
        self.__model_repo        = detection_model_repo
        self.__markup_repo       = markup_repo
        self.__user_repo         = user_repo
        self.__project_repo      = project_repo
        self.__dataset_repo      = dataset_repo
        self.__s3_file_repo      = s3_file_repo
        self.__data_service      = data_service
        self.__tasks_topic       = tasks_topic
        self.__feedback_topic    = feedback_topic
        self.__feedback_group    = feedback_group
        self.__processed_ttl_sec = processed_ttl_sec
        self.__link_ttl_sec      = link_ttl_sec

    def __refund_tokens(self, model_id: UUID) -> None:
        """Возвращает владельцу стоимость невыполненного обучения (повторный вызов вернёт 0)."""
        refund = self.__model_repo.refund_tokens(model_id)
        if refund is None:
            logger.warning(f'TrainingService: refund skipped, model {model_id} or its owner not found.')
            return
        refunded, balance = refund
        if refunded:
            logger.info(f'TrainingService: model {model_id} refunded {refunded} tokens, balance={balance}.')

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

    # ------------------------------------------------------------------ #
    # Пользовательский API моделей                                        #
    # ------------------------------------------------------------------ #

    def __to_public(self, model: DetectionModelDTO) -> TrainingModelPublicDTO:
        """Наружу — без POSIX-пути и ключа; ссылка на веса подписывается заново.

        Ссылка из обратной очереди presigned и со временем истекает, поэтому
        по координатам файла выдаётся свежая. Если подписать не удалось —
        отдаётся последняя присланная.
        """
        link = model.s3_link
        if model.s3_bucket and model.s3_key:
            try:
                link = self.__s3.get_https_url(
                    model.s3_bucket, model.s3_key, expires_in=self.__link_ttl_sec
                )
            except Exception as e:
                logger.warning(f'TrainingService: presign failed for model {model.id}: {e}')
        return TrainingModelPublicDTO(
            **model.model_dump(include=set(TrainingModelPublicDTO.model_fields) - {'s3_link'}),
            s3_link=link,
        )

    def __assert_access(self, current_user: UserDTO, owner_id: UUID) -> None:
        if current_user.role != UserRole.ADMINISTRATOR and current_user.id != owner_id:
            raise self.AccessDeniedException('Only the owner can access this resource')

    def __get_owned_dataset(
        self,
        current_user: UserDTO,
        user_id:      UUID,
        project_id:   UUID,
        dataset_id:   UUID,
    ):
        project = self.__project_repo.get_by_id(project_id)
        if project is None or project.user_id != user_id:
            raise self.NotFoundException(
                f'Project {project_id} not found for user {user_id}'
            )
        self.__assert_access(current_user, project.user_id)

        dataset = self.__dataset_repo.get_by_id(dataset_id)
        if dataset is None or dataset.project_id != project.id:
            raise self.NotFoundException(
                f'Dataset {dataset_id} not found in project {project_id}'
            )
        return project, dataset

    def get_training_cost(
        self,
        current_user: UserDTO,
        user_id:      UUID,
        project_id:   UUID,
        dataset_id:   UUID,
        start_dto:    TrainingStartDTO,
    ) -> TokenBillingDTO:
        """Стоимость обучения в токенах при выбранных настройках (без списания)."""
        self.__get_owned_dataset(current_user, user_id, project_id, dataset_id)
        return self.__data_service.get_tokens_coast(
            dataset_id    = dataset_id,
            training_task = start_dto,
        )

    def start_training(
        self,
        current_user: UserDTO,
        user_id:      UUID,
        project_id:   UUID,
        dataset_id:   UUID,
        start_dto:    TrainingStartDTO,
    ) -> TrainingModelPublicDTO:
        """Запуск обучения по датасету из URL: проверка владения, оплата, модель в БД, задача в очередь.

        Стоимость обучения списывается целиком до создания модели и
        запоминается в ней (`tokens_spent`). Если задачу не удалось
        опубликовать, модель помечается FAILED (иначе осталась бы в QUEUED
        навсегда), а токены возвращаются владельцу.
        """
        self.__get_owned_dataset(current_user, user_id, project_id, dataset_id)
        dataset_items = self.__markup_repo.list_training_items(dataset_id)

        billing = self.__data_service.pay_tokens(
            user_id       = user_id,
            dataset_id    = dataset_id,
            training_task = start_dto,
        )
        if not billing.success:
            raise self.PaymentRequiredException(
                f'Not enough tokens: training costs {billing.bill}, balance is {billing.balance}'
            )
        current_action_id = uuid4()
        try:
            model = self.__model_repo.create_model(
                user_id      = user_id,
                dataset_id   = dataset_id,
                model_type   = start_dto.model,
                train_type   = start_dto.train_type,
                train_mode   = start_dto.train_mode,
                epochs       = start_dto.epochs,
                train_params = start_dto.train_params,
                tokens_spent = billing.bill,

                last_action_id = current_action_id
            )
        except Exception:
            self.__user_repo.increase_balance(user_id, billing.bill)
            logger.warning(f'TrainingService: model not created, {billing.bill} tokens returned to user {user_id}.')
            raise

        message = TrainingTaskMessageDTO(
            task_id        = model.id,
            model          = start_dto.model,
            train_type     = start_dto.train_type,
            train_mode     = start_dto.train_mode,
            epochs         = start_dto.epochs,
            dataset        = dataset_items,
            train_params   = start_dto.train_params,
            last_action_id = current_action_id,
        )

        try:
            self.__kafka.create_message(self.__tasks_topic, message.model_dump_json())
        except Exception as e:
            self.__model_repo.set_status(model.id, TrainingStatus.FAILED)
            self.__refund_tokens(model.id)
            raise self.ServiceException(f'Failed to enqueue training task: {e}') from e

        logger.info(
            f'TrainingService: model {model.id} enqueued to "{self.__tasks_topic}" '
            f'(model={start_dto.model.value}, train_type={start_dto.train_type.value}, '
            f'train_mode={start_dto.train_mode.value}, epochs={start_dto.epochs}, '
            f'items={len(dataset_items)}, charged={billing.bill}, balance={billing.balance}).'
        )
        return self.__to_public(model)

    def restart_training(
            self,
            model_id:     UUID,
            current_user: UserDTO,
            restart_dto:  TrainingRestartDTO,
        ) -> TrainingModelPublicDTO:

            model = self.__model_repo.get_by_id(model_id=model_id)

            if model is None:
                raise self.ServiceException(f'Model with id {model_id} fo not exist')

            if current_user.id != model.user_id:
                raise self.AccessDeniedException(f'Model with id {model_id} can not be changed by user {current_user.id}')

            if model.status not in STATIC_TRAINING_STATUSES:
                raise self.ServiceException(f'Model with id {model_id} is currently running, wait for it to finish or cancel it first')

            trainig_task = TrainingStartDTO(
                model        = model.model_type,
                train_type   = model.train_type    if restart_dto.train_type is None else restart_dto.train_type,
                train_mode   = model.train_mode    if restart_dto.train_mode is None else restart_dto.train_mode,
                epochs       = model.epochs_target if restart_dto.epochs     is None else restart_dto.epochs,
                train_params = model.train_params  if not restart_dto.train_params   else restart_dto.train_params, # not d:dict == True -> d = {} or d is None
            )

            billing = self.__data_service.pay_tokens(
                user_id       = current_user.id,
                dataset_id    = model.dataset_id,
                training_task = trainig_task,
            )
            if not billing.success:
                raise self.PaymentRequiredException(
                    f'Not enough tokens: training costs {billing.bill}, balance is {billing.balance}'
                )

            dataset_items = self.__markup_repo.list_training_items(model.dataset_id)

            current_action_id = uuid4()

            message = TrainingTaskMessageDTO(
                task_id        = model.id,
                model          = trainig_task.model,
                train_type     = trainig_task.train_type,
                train_mode     = trainig_task.train_mode,
                start_epoch    = 0,
                epochs         = trainig_task.epochs,
                dataset        = dataset_items,
                train_params   = trainig_task.train_params,
                last_action_id = current_action_id,
                weights_path   = None
            )
            
            try:
                self.__kafka.create_message(self.__tasks_topic, message.model_dump_json())
            except Exception as e:
                self.__model_repo.set_status(model.id, TrainingStatus.FAILED)
                self.__user_repo.increase_balance(model.user_id, billing.bill)
                raise self.ServiceException(f'Failed to enqueue training task: {e}') from e
            
            model = self.__model_repo.update_model(
                model_id       = model.id,
                train_type     = trainig_task.train_type,
                train_mode     = trainig_task.train_mode,
                target_epochs  = trainig_task.epochs,
                epoch_done     = 0,
                last_action_id = current_action_id,
                train_params   = trainig_task.train_params,
                tokens_spent   = model.tokens_spent + billing.bill,
            )

            return self.__to_public(model)

    def continue_training(
            self,
            model_id:     UUID,
            current_user: UserDTO,
            continue_dto: TrainingContinueDTO,
        ) -> TrainingModelPublicDTO:

        model = self.__model_repo.get_by_id(model_id=model_id)

        if model is None:
            raise self.ServiceException(f'Model with id {model_id} fo not exist')

        if current_user.id != model.user_id:
            raise self.AccessDeniedException(f'Model with id {model_id} can not be changed by user {current_user.id}')

        if model.status not in STATIC_TRAINING_STATUSES:
            raise self.ServiceException(f'Model with id {model_id} is currently running, wait for it to finish or cancel it first')

        trainig_task = TrainingStartDTO(
            model        = model.model_type,
            train_type   = model.train_type,
            train_mode   = model.train_mode,
            epochs       = continue_dto.epochs,
            train_params = model.train_params,
        )

        billing = self.__data_service.pay_tokens(
            user_id       = current_user.id,
            dataset_id    = model.dataset_id,
            training_task = trainig_task,
        )
        if not billing.success:
            raise self.PaymentRequiredException(
                f'Not enough tokens: training costs {billing.bill}, balance is {billing.balance}'
            )

        dataset_items = self.__markup_repo.list_training_items(model.dataset_id)

        current_action_id = uuid4()

        message = TrainingTaskMessageDTO(
            task_id        = model.id,
            model          = trainig_task.model,
            train_type     = trainig_task.train_type,
            train_mode     = trainig_task.train_mode,
            start_epoch    = model.epochs_done,
            epochs         = trainig_task.epochs,
            dataset        = dataset_items,
            train_params   = trainig_task.train_params,
            last_action_id = current_action_id,
            weights_path   = None
        )
        
        try:
            self.__kafka.create_message(self.__tasks_topic, message.model_dump_json())
        except Exception as e:
            self.__model_repo.set_status(model.id, TrainingStatus.FAILED)
            self.__user_repo.increase_balance(model.user_id, billing.bill)
            raise self.ServiceException(f'Failed to enqueue training task: {e}') from e
        
        model = self.__model_repo.update_model(
            model_id       = model.id,
            train_type     = trainig_task.train_type,
            train_mode     = trainig_task.train_mode,
            target_epochs  = model.epochs_done + trainig_task.epochs,
            epoch_done     = model.epochs_done,
            last_action_id = current_action_id,
            train_params   = trainig_task.train_params,
            tokens_spent   = model.tokens_spent + billing.bill,
        )

        return self.__to_public(model)


    def stop_training(
        self, 
        model_id: UUID, 
        current_user: UserDTO,
        stop_dto: TrainingStopDTO,
    ) -> TrainingModelPublicDTO:

        model = self.__model_repo.get_by_id(model_id)

        if model is None:
            raise self.NotFoundException(f'Training task {model_id} not found')

        if current_user.id != model.user_id:
            raise self.AccessDeniedException(f'Model with id {model_id} can not be changed by user {current_user.id}')
        
        if model.status in STATIC_TRAINING_STATUSES or model.status is TrainingStatus.QUEUED_STOPPED_BY_USER:
            raise self.ServiceException(f'Model with id {model_id} is already stopped with status {model.status}')    
        
        model = self.__model_repo.set_status(model_id, TrainingStatus.QUEUED_STOPPED_BY_USER, last_action_id=uuid4())
        # final balance and status sets by confirming last message from training service

        return self.__to_public(model)

    def list_models(
        self,
        current_user: UserDTO,
        user_id:      UUID,
        project_id:   UUID,
        dataset_id:   UUID,
    ) -> list[TrainingModelPublicDTO]:
        self.__get_owned_dataset(current_user, user_id, project_id, dataset_id)
        return [self.__to_public(m) for m in self.__model_repo.list_by_dataset(dataset_id)]

    def get_model(
        self,
        current_user: UserDTO,
        user_id:      UUID,
        project_id:   UUID,
        dataset_id:   UUID,
        model_id:     UUID,
    ) -> TrainingModelPublicDTO:
        self.__get_owned_dataset(current_user, user_id, project_id, dataset_id)
        model = self.__model_repo.get_by_id_in_dataset(model_id, dataset_id)
        if model is None:
            raise self.NotFoundException(
                f'Model {model_id} not found in dataset {dataset_id}'
            )
        return self.__to_public(model)

    # ------------------------------------------------------------------ #
    # Обратная очередь: одна итерация демона                             #
    # ------------------------------------------------------------------ #

    def __resolve_checkpoint(self, checkpoint: CheckpointDTO) -> S3FileLinksDTO | None:
        """Координаты чекпоинта в VersityGW по присланным POSIX-пути и ссылке."""
        location = self.__s3.resolve_object(
            posix_path = checkpoint.posix_path,
            url        = checkpoint.s3_link,
        )
        if location is None:
            logger.warning(
                f'TrainingService: cannot resolve checkpoint location '
                f'(posix={checkpoint.posix_path}, link={checkpoint.s3_link}).'
            )
            return None
        bucket, key = location
        try:
            posix_path = str(self.__s3.get_posix_path(bucket, key))
        except ValueError:
            posix_path = checkpoint.posix_path
        return S3FileLinksDTO(
            bucket     = bucket,
            key        = key,
            posix_path = posix_path,
            https_url  = checkpoint.s3_link,
        )

    def consume_feedback_once(self) -> bool:
        """Читает и обрабатывает ОДНО сообщение обратной очереди.

        Возвращает True, если сообщение было (обработано/дубль/битое съедено),
        False — если очередь пуста. Исключения транспорта пробрасываются, чтобы
        демон сделал backoff.
        """
        try:
            raw = self.__kafka.consume_message(self.__feedback_topic, self.__feedback_group)
        except KafkaClient.TopicEmptyException:
            return False

        try:
            msg = TrainingFeedbackMessageDTO.model_validate_json(raw)
        except Exception as e:
            # Битое сообщение съедаем и логируем (позже — DLQ), очередь не блокируем.
            logger.error(f'TrainingService: bad feedback message dropped: {e}')
            return True

        model = self.__model_repo.get_by_id(msg.task_id)
        if model is None:
            logger.warning(f'TrainingService: feedback for unknown model {msg.task_id} (deleted?).')
            return True

        # Ключ Redis ставится только после записи в БД. Иначе повтор
        # (ребаланс, второй консьюмер) видит «уже обработано», а статус
        # так и остаётся QUEUED.
        dedup_key = f'training:feedback:{msg.task_id}:{msg.stage_index}'
        stage_accounted = (
            model.epochs_done >= msg.stage_index
            if msg.status is not TrainingStatus.FAILED
            else model.status is TrainingStatus.FAILED
        )
        if stage_accounted:
            self.__redis.register_processed(dedup_key, self.__processed_ttl_sec)
            logger.info(f'TrainingService: duplicate feedback "{dedup_key}" skipped.')
            return True

        # Результат этапа: файл весов, метрики, статус, эпохи — доступен сразу.
        # Обучение оплачено при запуске, поэтому за этап токены не списываются.
        checkpoint = self.__resolve_checkpoint(msg.checkpoint) if msg.checkpoint else None
        updated = self.__model_repo.apply_stage(
            model_id    = msg.task_id,
            stage_index = msg.stage_index,
            status      = msg.status,
            metrics     = msg.metrics,
            checkpoint  = checkpoint,
        )

        # Обучение завершилось ошибкой — возвращаем владельцу его стоимость.
        if updated is not None and updated.status is TrainingStatus.FAILED:
            self.__refund_tokens(msg.task_id)

        self.__redis.register_processed(dedup_key, self.__processed_ttl_sec)
        logger.info(
            f'TrainingService: model={msg.task_id} stage={msg.stage_index} '
            f'status={msg.status.value} gpu_seconds={msg.resources.gpu_seconds} '
            f'checkpoint={checkpoint.key if checkpoint else None}.'
        )
        return True

    # ------------------------------------------------------------------ #
    # HTTP-шлюз доступности (вызывает сервис обучения перед каждым этапом) #
    # ------------------------------------------------------------------ #

    def get_task_status(
        self,
        task_id: UUID
    ) -> TaskStateCheckResponseDTO | None:
        res = self.__model_repo.get_by_id(model_id=task_id)
        return TaskStateCheckResponseDTO(
            task_id=res.id,
            last_action_id=res.last_action_id
        ) if res else None

    def update_tusk_on_chunk(
        self,
        task_id:    UUID,
        chunk_data: TrainingGateRequestDTO
    ) -> bool | None:

        try:
            model = self.__model_repo.get_by_id(model_id=task_id)

            if model is None:
                return None

            if chunk_data.status == GateReportStatus.LAST_ACTION_MISSMATCH:
                return True

            if chunk_data.status == GateReportStatus.ERROR:
                status = TrainingStatus.FAILED
            elif chunk_data.last_epoch == model.epochs_target:
                status = TrainingStatus.COMPLETED
            else:
                status = TrainingStatus.RUNNING

            s3_bucket, s3_key = chunk_data.checkpoint_posix.removeprefix(
                str(self.__posix_root).rstrip('/') + '/'
            ).split('/', 1)

            s3_file_data = self.__s3_file_repo.replace_model_checkpoint(
                s3_file_id = model.s3_file_id,
                key        = s3_key,
                bucket     = s3_bucket,
                s3_link    = chunk_data.checkpoint_link,
                s3_posix   = chunk_data.checkpoint_posix,
                user_id    = model.user_id
            )

            if s3_file_data is None:
                raise self.ServiceException('Failed to replace model checkpoint')

            upd_model = self.__model_repo.update_model_by_chunk(
                model_id   = model.id,
                last_epoch = chunk_data.last_epoch,
                s3_file_id = s3_file_data.id,
                metrics    = chunk_data.metrics.model_dump_json(),
                status     = status
            )

            if upd_model is None:
                raise self.ServiceException('Failed to update model by chunk')

            return True

        except Exception as e:
            logger.exception(
                f'TrainingService: failed to update task {task_id}: {e}'
            )

            self.__model_repo.set_status(
                task_id,
                TrainingStatus.FAILED,
                last_action_id=uuid4()
            )

            return False

    def evaluate_gate(self, task_id: UUID, last_stage: int) -> TaskGateResponseDTO:
        """Решает, можно ли продолжать обучение модели `task_id`.

        STOP     — обучение завершено (пользователем/системно) или модель удалена
                   вместе с датасетом (ошибку сервис обучения счёл бы WAIT и ждал бы вечно);
        CONTINUE — обучение ещё идёт. Баланс и учёт этапа не проверяются:
                   обучение оплачено при запуске, шлюз только останавливает прогон.
        `last_stage` принимается для совместимости с сервисом обучения.
        """
        model = self.__model_repo.get_by_id(task_id)
        if model is None:
            logger.info(f'TrainingService: gate STOP for missing model {task_id}.')
            return TaskGateResponseDTO(
                task_id=task_id, status=TrainingStatus.STOPPED_BY_USER, balance=0, action=GateAction.STOP
            )

        balance = self.__user_repo.get_balance(model.user_id) or 0

        if model.status in STATIC_TRAINING_STATUSES:
            return TaskGateResponseDTO(
                task_id=task_id, status=model.status, balance=balance, action=GateAction.STOP
            )

        return TaskGateResponseDTO(
            task_id=task_id, status=TrainingStatus.RUNNING, balance=balance, action=GateAction.CONTINUE
        )

    # ------------------------------------------------------------------ #
    # Снимок состояния для WebSocket user/status                          #
    # ------------------------------------------------------------------ #

    def get_user_status(self, user_id: UUID) -> UserTrainingStatusDTO:
        """Баланс токенов + модели пользователя с метриками (список пуст, если обучений нет)."""
        balance = self.__user_repo.get_balance(user_id) or 0
        models  = [self.__to_public(m) for m in self.__model_repo.list_by_user(user_id)]
        return UserTrainingStatusDTO(user_id=user_id, balance=balance, models=models)
