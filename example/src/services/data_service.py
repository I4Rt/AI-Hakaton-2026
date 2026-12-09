# сервис отвечает за управление данными и бизнес логику
# реализуется благодарая композиции из клиентов, репозиториев итп, методы вызывают 
# внутренние ссылки на эти инструменты и производят с ними операции реализующие бизнес логику
#
# На каждый эндпоинт API заводится отдельный метод сервиса: в роутере остаются
# только валидации и проверки доступа.

from .service_protocol import ServiceProtocol

from src.clients.versitygw_client import VersityGWClient
from src.clients.redis_client import RedisClient
from src.clients.smtp_client import SMTPClient
from src.db.repos.repo_protocol import RepoProtocol
from src.db.repos.user_repo import UserRepo
from src.db.repos.project_repo import ProjectRepo
from src.db.repos.project_label_repo import ProjectLabelRepo
from src.db.repos.dataset_repo import DatasetRepo
from src.db.repos.s3_file_repo import S3FileRepo
from src.db.repos.markup_repo import MarkupRepo

from .diskcache_service import DiskcacheService

from src.dto.user_dto import UserCreateDTO, UserUpdateDTO, UserDTO, PasswordChangeDTO, PasswordChangeStatusDTO, UserPublicDTO
from src.dto.project_dto import ProjectCreateDTO, ProjectDTO
from src.dto.label_dto import LabelCreateDTO, LabelUpdateDTO, ProjectLabelDTO
from src.dto.dataset_dto import DatasetCreateDTO, DatasetDTO, DatasetFileListDeleteRequestDTO, DatasetFileDeleteStatusDTO, DatasetFileDeleteStatusListDTO
from src.dto.markup_dto import CocoMarkupDTO, MarkupItemDTO
from src.dto.s3_file_dto import S3FileDTO, S3ObjectDTO, S3ObjectRefDTO, FileUploadResultDTO, S3FileListDTO, S3DeleteStatusDTO, S3DeleteStatusListDTO
from src.dto.training_dto import TrainingStartDTO
from src.dto.conversion_dto import *
from src.dto.billing_dto import TokenBillingDTO, BillingResultDTO, TrainingTokensBillingUpdateDTO, TrainingTokensBillingDTO
from src.dto.deploy_dto import DeployLinkDTO
from src.dto.mail_dto import MailDTO, MailCodeDTO, MailStatusDTO, MailCodeAcceptDTO, MailBodyDTO

from src.tools.user_role import UserRole
from src.tools.ml_task import MLTask
from src.tools.content_type import ContentType
from src.tools.markup_type import MarkupType
from src.tools.mail_status import MailStatus, MailCodeStatus
from src.tools.mail_template import CODE_MAIL_TEMPLATE, CODE_PW_RESET_TEMPLATE
from src.tools.train_mode_preset import recommended_epochs
from src.tools.security import hash_password, verify_password

import secrets

from loguru import logger
from uuid import UUID, uuid4
from datetime import datetime, timedelta, timezone
import pathlib
import secrets

# Ключи объектов в бакете. Путь прописывается вручную, файл уже лежит в бакете.
# Пустая строка = ссылки ещё нет (404).
DEPLOY_LINK_TTL_SEC = 3600

MAX_UPLOAD_BYTES  = 50 * 1024 * 1024
ALLOWED_IMAGE_EXT = {'.jpg', '.jpeg', '.png', '.bmp', '.webp', '.tif', '.tiff'}

# Браузерный WebSocket не умеет слать Authorization. Ticket одноразовый и короткий.
WS_TICKET_TTL_SEC = 60
_WS_TICKET_PREFIX = 'ws-ticket:'

class DataService(ServiceProtocol):

    __S3_IMG_MOUKUP = 'https://github.com/radxa-build/radxa-cm5-io/releases/download/rsdk-b3/radxa-cm5-io_bookworm_kde_b3.output.img.xz'
    __S3_LOCAL_SERVICE_MOUKUP_DOWNLOAD_LINK = 'https://storage.yandexcloud.net/stp-iso/RadxaFlashAgent.exe'

    def __init__(
        self,
        s3_client:          VersityGWClient,
        s3_bucket:          str,
        s3_models_bucket:   str,
        diskcache_service:  DiskcacheService,
        redis_client:       RedisClient,
        smtp_client:        SMTPClient,
        user_repo:          UserRepo,
        project_repo:       ProjectRepo,
        project_label_repo: ProjectLabelRepo,
        dataset_repo:       DatasetRepo,
        s3_file_repo:       S3FileRepo,
        markup_repo:        MarkupRepo,
        email_code_expire_timeout: int
    ):
        """`s3_bucket` — бакет VersityGW для изображений датасетов и аватаров;
        `s3_models_bucket` — бакет прогонов моделей (удаляются вместе с датасетом)."""
        self.__s3_client          = s3_client
        self.__s3_bucket          = s3_bucket
        self.__s3_models_bucket   = s3_models_bucket
        self.__diskcache_service  = diskcache_service
        self.__redis              = redis_client
        self.__smtp_client        = smtp_client

        self.__user_repo          = user_repo
        self.__project_repo       = project_repo
        self.__project_label_repo = project_label_repo
        self.__dataset_repo       = dataset_repo
        self.__s3_file_repo       = s3_file_repo
        self.__markup_repo        = markup_repo

        self.__email_code_expire_timeout = email_code_expire_timeout

    def on_startup_initialization(self):
        """Готовность сервиса. Схема БД создаётся раньше, на шаге init_storage."""
        logger.info('DataService: initialized.')

    def increase_balance(self, user_id: UUID, amount: int) -> int:
        """Mock-пополнение баланса токенов. Возвращает новый остаток."""
        balance = self.__user_repo.increase_balance(user_id, amount)
        if balance is None:
            raise self.NotFoundException(f'User with id {user_id} does not exist')
        logger.info(f'DataService: user {user_id} balance increased by {amount} -> {balance}')
        return balance
    
    def get_tokens_coast(
        self,
        dataset_id: UUID,
        training_task: TrainingStartDTO
    ) -> TokenBillingDTO:
        dataset_train_size = self.__markup_repo.get_dataset_size(
            dataset_id=dataset_id
        )
        if not dataset_train_size: # None or 0
            raise self.ServiceException(
                f'DataService.pay_tokens: Empty dataset for training'
            )
        
        model_multiplicator         = self.__diskcache_service.get_model_billing_multiplicator(training_task.model)
        training_mode_multiplicator = self.__diskcache_service.get_training_mode_billing_multiplicator(training_task.train_mode)

        epoch_multiplicator         = self.__diskcache_service.get_epoch_billing_multiplicator()
        samples_multiplicator       = self.__diskcache_service.get_samples_billing_multiplicator()
        tokens_multiplicator        = self.__diskcache_service.get_tokens_billing_multiplicator()

        tokens_billing = round(tokens_multiplicator * model_multiplicator * training_mode_multiplicator * \
            (samples_multiplicator * dataset_train_size) * \
            (epoch_multiplicator * training_task.epochs if training_task.epochs is not None else recommended_epochs(training_task.train_mode))
        )
        return TokenBillingDTO(
            bill=tokens_billing
        )

    def get_training_tokens_billing_multiplicator(
        self
    ) -> TrainingTokensBillingDTO:
        return TrainingTokensBillingDTO(
            model_multiplier=self.__diskcache_service.get_model_billing_multiplicators(),
            mode_multiplier=self.__diskcache_service.get_training_mode_billing_multiplicators(),
            sample_multiplier=self.__diskcache_service.get_samples_billing_multiplicator(),
            tokens_multiplier=self.__diskcache_service.get_tokens_billing_multiplicator(),
            epoch_multiplier=self.__diskcache_service.get_epoch_billing_multiplicator()
        )

    def update_training_tokens_billing_multiplicator(
        self,
        training_tokens_update_dto: TrainingTokensBillingUpdateDTO
    ) -> TrainingTokensBillingDTO:

        if training_tokens_update_dto.model_multiplier is not None:
            for model_type, multiplicator in training_tokens_update_dto.model_multiplier.items():
                self.__diskcache_service.patch_model_billing_multiplicator(model_type, multiplicator)

        if training_tokens_update_dto.mode_multiplier is not None:
            for training_mode, multiplicator in training_tokens_update_dto.mode_multiplier.items():
                self.__diskcache_service.patch_training_mode_billing_multiplicator(training_mode, multiplicator)

        if training_tokens_update_dto.sample_multiplier is not None:
            self.__diskcache_service.patch_samples_billing_multiplicator(
                training_tokens_update_dto.sample_multiplier
            )

        if training_tokens_update_dto.tokens_multiplier is not None:
            self.__diskcache_service.patch_tokens_billing_multiplicator(
                training_tokens_update_dto.tokens_multiplier
            )

        if training_tokens_update_dto.epoch_multiplier is not None:
                self.__diskcache_service.patch_epoch_billing_multiplicator(
                    training_tokens_update_dto.epoch_multiplier
                )

        return TrainingTokensBillingDTO(
            model_multiplier=self.__diskcache_service.get_model_billing_multiplicators(),
            mode_multiplier=self.__diskcache_service.get_training_mode_billing_multiplicators(),
            sample_multiplier=self.__diskcache_service.get_samples_billing_multiplicator(),
            tokens_multiplier=self.__diskcache_service.get_tokens_billing_multiplicator(),
            epoch_multiplier=self.__diskcache_service.get_epoch_billing_multiplicator()
        )


    def pay_tokens( # TODO: reserve service
        self,
        user_id: UUID,
        dataset_id: UUID,
        training_task: TrainingStartDTO
    ) -> BillingResultDTO:

        bill = self.get_tokens_coast(
            dataset_id    = dataset_id,
            training_task = training_task
        )

        avaliable_tokens, successfull = self.__user_repo.charge_tokens(
            user_id = user_id,
            cost    = bill.bill
        )

        return BillingResultDTO(
            success = successfull,
            bill    = bill.bill,
            balance = avaliable_tokens
        )

    # ------------------------------------------------------------------ users

    def create_user(
        self,
        user_dto: UserCreateDTO,
        role:     UserRole = UserRole.CONSUMER
    ) -> UserDTO:
        """Регистрация пользователя.

        Актуальность почты на первом этапе не проверяется (второй этап).
        Роль по умолчанию CONSUMER; ADMINISTRATOR создаётся только из консоли.
        """
        try:
            return self.__user_repo.create_user(
                login         = user_dto.login,
                mail          = user_dto.mail,
                password_hash = hash_password(user_dto.password),
                user_name     = user_dto.user_name,
                role          = role
            )
        except UserRepo.EntityAlreadyExistsException as e:
            raise self.AlreadyExistsException(str(e)) from e

    def update_user_safe(
        self,
        user_id: UUID,
        user_update_dto: UserUpdateDTO
    ) -> UserDTO:
        try:
            return self.__user_repo.update_user_safe(
                user_id       = user_id,
                user_name     = user_update_dto.user_name,
            )
        except UserRepo.EntityNotFoundException as e:
            raise self.NotFoundException(str(e)) from e

    def authenticate_user(
        self,
        login:    str,
        password: str
    ) -> UserDTO:
        """Проверка пары логин/пароль. Возвращает пользователя без хэша."""
        credentials = self.__user_repo.get_credentials_by_login(login)

        if credentials is None or not verify_password(password, credentials.password_hash):
            raise self.AuthenticationException('Invalid login or password')

        if not credentials.active:
            raise self.AuthenticationException('User is deactivated')

        return UserDTO(**credentials.model_dump(exclude={'password_hash'}))

    def issue_ws_ticket(self, user_id: UUID) -> tuple[str, int]:
        """Выпускает одноразовый ticket для WebSocket `/user/status`.

        Возвращает `(ticket, ttl_секунд)`. Повторно использовать ticket нельзя:
        handshake забирает его из Redis атомарно. Если Redis недоступен —
        ticket не выдаём.
        """
        ticket = secrets.token_urlsafe(32)
        stored = self.__redis.set_expiring(
            f'{_WS_TICKET_PREFIX}{ticket}',
            str(user_id),
            WS_TICKET_TTL_SEC,
        )
        if not stored:
            raise self.StorageException('Cannot issue WebSocket ticket')
        logger.info(f'DataService: ws ticket issued for user {user_id}')
        return ticket, WS_TICKET_TTL_SEC

    def consume_ws_ticket(self, ticket: str) -> UUID | None:
        """Забирает ticket и возвращает id пользователя. None — ticket недействителен."""
        if not ticket or len(ticket) > 128:
            return None
        raw = self.__redis.take(f'{_WS_TICKET_PREFIX}{ticket}')
        if raw is None:
            return None
        try:
            return UUID(raw)
        except ValueError:
            return None

    def set_user_avatar(
        self,
        current_user: UserDTO,
        user_id:      UUID,
        filename:     str | None,
        data:         bytes,
        mime_type:    str | None
    ) -> UserDTO:
        """Смена аватара пользователя.

        Порядок: загрузка нового изображения в S3 → запись ссылки/ключа в БД.
        Только после успешного коммита удаляется прежний объект аватара из S3.
        При сбое записи в БД только что загруженный объект удаляется
        компенсирующим действием.
        """
        self.__assert_access(current_user, user_id)

        extension = self.__validate_image_payload(filename, data, mime_type)

        s3_key = f'avatars/{user_id}/{uuid4()}{extension}'

        self.__put_object(s3_key, data, mime_type)
        new_ref = S3ObjectRefDTO(key=s3_key)

        try:
            user, old_key = self.__user_repo.set_avatar(
                user_id = user_id,
                s3_link = self.__s3_client.get_public_url(self.__s3_bucket, s3_key),
                s3_key  = s3_key
            )
        except Exception:
            # компенсация: в БД ссылка не обновилась, новый объект в S3 не нужен
            self.__safe_remove_object(new_ref)
            raise

        if user is None:
            self.__safe_remove_object(new_ref)
            raise self.NotFoundException(f'User {user_id} not found')

        # старый аватар убираем только после успешной записи новой ссылки
        if old_key:
            self.__safe_remove_object(S3ObjectRefDTO(key=old_key))

        logger.info(f'Avatar updated for user {user_id}: {s3_key}')
        return user

    def delete_user(
        self,
        user_id: UUID
    ) -> None:
        deleted, refs = self.__user_repo.delete_user(user_id)
        if not deleted:
            raise self.NotFoundException(f'User {user_id} not found')

        # объекты в S3 (аватар, изображения и модели пользователя) удаляем после коммита БД
        for ref in refs:
            self.__safe_remove_object(ref)

    def get_user(
        self,
        user_id: UUID
    ) -> UserDTO:
        user = self.__user_repo.get_by_id(user_id)
        if user is None:
            raise self.NotFoundException(f'User {user_id} not found')
        return user

    def list_users(self) -> list[UserDTO]:
        return self.__user_repo.list_users()

    # ------------------------------------------------------- проверки доступа

    def __assert_access(self, current_user: UserDTO, owner_id: UUID) -> None:
        """Доступ только у владельца; администратор видит всё. Шаринга пока нет."""
        if current_user.role != UserRole.ADMINISTRATOR and current_user.id != owner_id:
            raise self.AccessDeniedException('Only the owner can access this resource')

    def __get_owned_project(
        self,
        current_user: UserDTO,
        project_id:   UUID
    ) -> ProjectDTO:
        project = self.__project_repo.get_by_id(project_id)
        if project is None:
            raise self.NotFoundException(f'Project {project_id} not found')
        self.__assert_access(current_user, project.user_id)
        return project

    def __get_owned_dataset(
        self,
        current_user: UserDTO,
        project_id:   UUID,
        dataset_id:   UUID
    ) -> tuple[ProjectDTO, DatasetDTO]:
        project = self.__get_owned_project(current_user, project_id)
        dataset = self.__dataset_repo.get_by_id(dataset_id)
        if dataset is None or dataset.project_id != project.id:
            raise self.NotFoundException(
                f'Dataset {dataset_id} not found in project {project_id}'
            )
        return project, dataset

    def __get_owned_image(
        self,
        current_user: UserDTO,
        project_id:   UUID,
        dataset_id:   UUID,
        file_id:      UUID
    ) -> tuple[ProjectDTO, DatasetDTO, MarkupItemDTO]:
        """Находит изображение в датасете по file_id.

        Изображение присутствует в датасете, только если для пары
        (dataset_id, file_id) существует строка Markup (см. 6.3). Она же несёт
        разметку этого изображения.
        """
        project, dataset = self.__get_owned_dataset(current_user, project_id, dataset_id)
        markup = self.__markup_repo.get_by_dataset_file(dataset.id, file_id)
        if markup is None:
            raise self.NotFoundException(
                f'Image {file_id} not found in dataset {dataset_id}'
            )
        return project, dataset, markup

    # --------------------------------------------------------------- projects

    def create_project(
        self,
        current_user: UserDTO,
        project_dto:  ProjectCreateDTO
    ) -> ProjectDTO:
        try:
            return self.__project_repo.create_project(
                user_id      = current_user.id,
                project_name = project_dto.project_name,
                project_type = project_dto.project_type
            )
        except RepoProtocol.EntityAlreadyExistsException as e:
            raise self.AlreadyExistsException(str(e)) from e

    def list_projects(self, current_user: UserDTO) -> list[ProjectDTO]:
        return self.__project_repo.list_by_user(current_user.id)

    def get_project(self, current_user: UserDTO, project_id: UUID) -> ProjectDTO:
        return self.__get_owned_project(current_user, project_id)

    def rename_project(
        self,
        current_user: UserDTO,
        project_id:   UUID,
        project_name: str
    ) -> ProjectDTO:
        """Переименование. Тип задачи проекта менять нельзя."""
        self.__get_owned_project(current_user, project_id)
        try:
            project = self.__project_repo.rename_project(project_id, project_name)
        except RepoProtocol.EntityAlreadyExistsException as e:
            raise self.AlreadyExistsException(str(e)) from e

        if project is None:
            raise self.NotFoundException(f'Project {project_id} not found')
        return project

    def delete_project(self, current_user: UserDTO, project_id: UUID) -> None:
        """Удаление проекта. Классы, датасеты и разметка уходят каскадом.

        Файлы, потерявшие последнюю ссылку, удаляются и из S3 — уже после
        успешного коммита транзакции.
        """
        self.__get_owned_project(current_user, project_id)

        deleted, orphans = self.__project_repo.delete_project(project_id)
        if not deleted:
            raise self.NotFoundException(f'Project {project_id} not found')

        for ref in orphans:
            self.__safe_remove_object(ref)

    # ----------------------------------------------------------- ProjectLabel

    def create_label(
        self,
        current_user: UserDTO,
        project_id:   UUID,
        label_dto:    LabelCreateDTO
    ) -> ProjectLabelDTO:
        self.__get_owned_project(current_user, project_id)
        try:
            return self.__project_label_repo.create_label(
                project_id  = project_id,
                label_name  = label_dto.label_name,
                label_color = label_dto.label_color
            )
        except RepoProtocol.EntityAlreadyExistsException as e:
            raise self.AlreadyExistsException(str(e)) from e
        except RepoProtocol.RepoException as e:
            raise self.ValidationException(str(e)) from e

    def update_label(
        self,
        current_user: UserDTO,
        project_id:   UUID,
        label_id:     UUID,
        label_dto:    LabelUpdateDTO
    ) -> ProjectLabelDTO:
        self.__get_owned_project(current_user, project_id)

        existing = self.__project_label_repo.get_by_id(label_id)
        if existing is None or existing.project_id != project_id:
            raise self.NotFoundException(
                f'Label {label_id} not found in project {project_id}'
            )

        try:
            return self.__project_label_repo.update_label(
                label_id    = label_id,
                label_name  = label_dto.label_name,
                label_color = label_dto.label_color
            )
        except RepoProtocol.EntityAlreadyExistsException as e:
            raise self.AlreadyExistsException(str(e)) from e
        except RepoProtocol.EntityNotFoundException as e:
            raise self.NotFoundException(str(e)) from e
        except RepoProtocol.RepoException as e:
            raise self.ValidationException(str(e)) from e

    def list_labels(
        self,
        current_user: UserDTO,
        project_id:   UUID
    ) -> list[ProjectLabelDTO]:
        self.__get_owned_project(current_user, project_id)
        return self.__project_label_repo.list_by_project(project_id)

    def delete_label(
        self,
        current_user: UserDTO,
        project_id:   UUID,
        label_id:     UUID
    ) -> None:
        self.__get_owned_project(current_user, project_id)

        label = self.__project_label_repo.get_by_id(label_id)
        if label is None or label.project_id != project_id:
            raise self.NotFoundException(
                f'Label {label_id} not found in project {project_id}'
            )
        self.__project_label_repo.delete_label(label_id)

    # --------------------------------------------------------------- datasets

    def create_dataset(
        self,
        current_user: UserDTO,
        project_id:   UUID,
        dataset_dto:  DatasetCreateDTO
    ) -> DatasetDTO:
        self.__get_owned_project(current_user, project_id)
        try:
            return self.__dataset_repo.create_dataset(
                project_id   = project_id,
                dataset_name = dataset_dto.dataset_name
            )
        except RepoProtocol.EntityAlreadyExistsException as e:
            raise self.AlreadyExistsException(str(e)) from e

    def list_datasets(
        self,
        current_user: UserDTO,
        project_id:   UUID
    ) -> list[DatasetDTO]:
        self.__get_owned_project(current_user, project_id)
        return self.__dataset_repo.list_by_project(project_id)

    def get_dataset(
        self,
        current_user: UserDTO,
        project_id:   UUID,
        dataset_id:   UUID
    ) -> DatasetDTO:
        _, dataset = self.__get_owned_dataset(current_user, project_id, dataset_id)
        return dataset

    def rename_dataset(
        self,
        current_user: UserDTO,
        project_id:   UUID,
        dataset_id:   UUID,
        dataset_name: str
    ) -> DatasetDTO:
        self.__get_owned_dataset(current_user, project_id, dataset_id)
        try:
            dataset = self.__dataset_repo.rename_dataset(dataset_id, dataset_name)
        except RepoProtocol.EntityAlreadyExistsException as e:
            raise self.AlreadyExistsException(str(e)) from e

        if dataset is None:
            raise self.NotFoundException(f'Dataset {dataset_id} not found')
        return dataset

    def delete_dataset(
        self,
        current_user: UserDTO,
        project_id:   UUID,
        dataset_id:   UUID
    ) -> None:
        """Удаление датасета вместе с разметкой и осиротевшими файлами."""
        self.__get_owned_dataset(current_user, project_id, dataset_id)

        deleted, orphans = self.__dataset_repo.delete_dataset(dataset_id)
        if not deleted:
            raise self.NotFoundException(f'Dataset {dataset_id} not found')

        for ref in orphans:
            self.__safe_remove_object(ref)

    # ------------------------------------------------------- файлы и разметка

    def __validate_markup(
        self,
        project: ProjectDTO,
        markup:  CocoMarkupDTO
    ) -> None:
        """Сверяет разметку с классами проекта и типом задачи."""
        allowed_indexes = self.__project_label_repo.list_indexes(project.id)

        for number, annotation in enumerate(markup.annotations):
            if annotation.category_id not in allowed_indexes:
                raise self.ValidationException(
                    f'annotation #{number}: category_id {annotation.category_id} '
                    f'is not a label_index of project {project.id}'
                )

            if project.project_type is MLTask.DETECTION and annotation.bbox is None:
                raise self.ValidationException(
                    f'annotation #{number}: bbox is required for a DETECTION project'
                )

            if project.project_type is MLTask.SEGMENTATION and annotation.segmentation is None:
                raise self.ValidationException(
                    f'annotation #{number}: segmentation is required for a SEGMENTATION project'
                )

    def upload_image_to_dataset(
        self,
        current_user: UserDTO,
        project_id:   UUID,
        dataset_id:   UUID,
        filename:     str | None,
        data:         bytes,
        mime_type:    str | None,
        markup_type:  MarkupType = MarkupType.TRAIN
    ) -> FileUploadResultDTO:
        """Загрузка изображения в датасет — одна логическая операция (см. 6.3).

        Порядок: загрузка в S3 → запись S3FileModel → пустой Markup.
        Записи в БД создаются в одной транзакции; при её сбое объект в S3
        удаляется компенсирующим действием.
        """
        project, dataset = self.__get_owned_dataset(current_user, project_id, dataset_id)

        extension = self.__validate_image_payload(filename, data, mime_type)

        s3_key = f'{project.user_id}/{project.id}/{dataset.id}/{uuid4()}{extension}'

        stored = self.__put_object(s3_key, data, mime_type)

        try:
            s3_file, markup_id = self.__markup_repo.create_file_with_markup(
                user_id      = current_user.id,
                dataset_id   = dataset.id,
                s3_link      = self.__s3_client.get_public_url(self.__s3_bucket, s3_key),
                s3_key       = s3_key,
                s3_posix     = stored.posix_path,
                s3_bucket    = self.__s3_bucket,
                content_type = ContentType.IMAGE,
                markup_type  = markup_type
            )
        except Exception:
            # компенсация: в БД записи не появилось, объект в S3 не нужен
            self.__safe_remove_object(S3ObjectRefDTO(bucket=self.__s3_bucket, key=s3_key))
            raise

        self.__dataset_repo.touch(dataset.id)
        logger.info(f'File uploaded to dataset {dataset.id}: {s3_key}')
        return FileUploadResultDTO(
            file        = s3_file,
            markup_id   = markup_id,
            markup_type = markup_type
        )

    # ---- изображения внутри датасета: /project/{}/dataset/{}/image ----------
    
    def list_dataset_images(
        self,
        current_user: UserDTO,
        project_id:   UUID,
        dataset_id:   UUID,
        limit:        int | None,
        offset:       int,
    ) -> list[MarkupItemDTO]:
        """Состав датасета: по записи на каждое изображение вместе с разметкой."""
        _, dataset = self.__get_owned_dataset(current_user, project_id, dataset_id)
        return self.__markup_repo.list_by_dataset(dataset.id, limit=limit, offset=offset)

    def remove_image_from_dataset(
        self,
        current_user: UserDTO,
        project_id:   UUID,
        dataset_id:   UUID,
        file_id:      UUID
    ) -> None:
        """Убирает изображение из датасета по правилам 6.3 (адресация по file_id).

        Объект в S3 удаляется только после успешного коммита транзакции и только
        если на файл не осталось других ссылок.
        """
        _, dataset, _ = self.__get_owned_image(
            current_user, project_id, dataset_id, file_id
        )

        deleted, orphan = self.__markup_repo.delete_from_dataset_by_file(
            dataset.id, file_id
        )
        if not deleted:
            raise self.NotFoundException(
                f'Image {file_id} not found in dataset {dataset_id}'
            )

        if orphan is not None:
            self.__safe_remove_object(orphan)

        self.__dataset_repo.touch(dataset.id)

    def delete_S3_permanently(
        self,
        s3_file_list_dto: S3FileListDTO
    ) -> S3DeleteStatusListDTO:
        status = []

        for s3_obj_id in s3_file_list_dto.id_list:
            try:
                db_obj_deleted = self.__s3_file_repo.delete_file(s3_obj_id)
                if db_obj_deleted:
                    self.__s3_client.delete_object(
                        bucket = db_obj_deleted.bucket,
                        key    = db_obj_deleted.key
                    )
                    status.append(
                        S3DeleteStatusDTO(
                            obj_id  = s3_obj_id,
                            success = True,
                        )
                    )
                else:
                    status.append(
                        S3DeleteStatusDTO(
                            obj_id  = s3_obj_id,
                            success = False,
                            context = f"File was not deleted from the DB (do not exist)",
                        )
                    )
            except Exception as e:
                status.append(
                    S3DeleteStatusDTO(
                        obj_id  = s3_obj_id,
                        success = False,
                        context = f"File was not deleted with exception {type(e)}:{e}",
                    )
                )

        return S3DeleteStatusListDTO(
            status_list=status
        )

    def delete_image_from_dataset(
        self,
        dataset_file_delete_request_dto: DatasetFileListDeleteRequestDTO
    ) -> DatasetFileDeleteStatusListDTO:
        status = []
        
        for s3_obj in dataset_file_delete_request_dto.file_list:
            try:
                db_obj_deleted = self.__markup_repo.delete_from_dataset_by_file(
                    dataset_id=dataset_file_delete_request_dto.dataset_id,
                    s3_file_id=s3_obj.id
                )
                if db_obj_deleted[0] and db_obj_deleted[1]:
                    if s3_obj.permanent:
                        self.__s3_client.delete_object(
                            bucket = db_obj_deleted[1].bucket,
                            key    = db_obj_deleted[1].key
                        )
                    status.append(
                        DatasetFileDeleteStatusDTO(
                            obj_id  = s3_obj.id,
                            success = True,
                        )
                    )
                else:
                    status.append(
                        DatasetFileDeleteStatusDTO(
                            obj_id  = s3_obj.id,
                            success = False,
                            context = f"File was not deleted from the DB (do not exist)",
                        )
                    )
            except Exception as e:
                status.append(
                    DatasetFileDeleteStatusDTO(
                        obj_id  = s3_obj.id,
                        success = False,
                        context = f"File was not deleted with exception {type(e)}:{e}",
                    )
                )

        return DatasetFileDeleteStatusListDTO(
            dataset_id  = dataset_file_delete_request_dto.dataset_id,
            status_list = status
        )
        
        
    # ---- разметка изображения: /project/{}/dataset/{}/image/{}/coco ---------

    def get_image_markup(
        self,
        current_user: UserDTO,
        project_id:   UUID,
        dataset_id:   UUID,
        file_id:      UUID
    ) -> MarkupItemDTO:
        _, _, markup = self.__get_owned_image(
            current_user, project_id, dataset_id, file_id
        )
        return markup

    def update_image_markup(
        self,
        current_user: UserDTO,
        project_id:   UUID,
        dataset_id:   UUID,
        file_id:      UUID,
        markup_dto:   CocoMarkupDTO
    ) -> MarkupItemDTO:
        """Полная замена разметки изображения (сверка с классами и типом задачи)."""
        project, dataset, _ = self.__get_owned_image(
            current_user, project_id, dataset_id, file_id
        )
        self.__validate_markup(project, markup_dto)

        markup = self.__markup_repo.update_labels_by_dataset_file(
            dataset.id, file_id, markup_dto.model_dump()
        )
        if markup is None:
            raise self.NotFoundException(
                f'Image {file_id} not found in dataset {dataset_id}'
            )

        self.__dataset_repo.touch(dataset.id)
        return markup

    def update_image_markup_type(
        self,
        current_user: UserDTO,
        project_id:   UUID,
        dataset_id:   UUID,
        file_id:      UUID,
        markup_type:  MarkupType
    ) -> MarkupItemDTO:
        """Меняет тип использования изображения в обучении (TRN/VAL/TST)."""
        _, dataset, _ = self.__get_owned_image(
            current_user, project_id, dataset_id, file_id
        )
        markup = self.__markup_repo.update_markup_type_by_dataset_file(
            dataset.id, file_id, markup_type
        )
        if markup is None:
            raise self.NotFoundException(
                f'Image {file_id} not found in dataset {dataset_id}'
            )
        self.__dataset_repo.touch(dataset.id)
        return markup

    def set_auth_code(
        self,
        mail_dto: MailDTO,
    ) -> MailStatusDTO:
        #TODO: add ip validation (check)
        exist_code = self.__redis.get(mail_dto.mail)

        if not exist_code:
            code = f"{secrets.randbelow(1_000_000):06d}"

            self.__smtp_client.send_mail(
                MailBodyDTO(
                    recipient=mail_dto.mail,
                    mail = CODE_MAIL_TEMPLATE.format(code)
                )
            )

            self.__redis.set_expiring(
                key = mail_dto.mail,
                value = code,
                ttl_seconds=self.__email_code_expire_timeout
            )
            logger.debug(f'Code for mail {mail_dto.mail} is "{code}"')
            return MailStatusDTO(
                success = True,
                status = MailStatus.CREATED
            )
        return MailStatusDTO(
            success = True,
            status = MailStatus.EXIST
        )

    def accept_auth_code(
        self,
        mail_code_dto: MailCodeDTO
    ) -> MailCodeAcceptDTO:
        
        exist_code = self.__redis.get(mail_code_dto.mail)
        if exist_code:
            print(exist_code, mail_code_dto.code, exist_code == mail_code_dto.code)
            if exist_code.decode("utf-8") == mail_code_dto.code:
                self.__redis.remove(mail_code_dto.mail)
                return MailCodeAcceptDTO(
                    success = True,
                    status= MailCodeStatus.ACCEPTED
                )
            return MailCodeAcceptDTO(
                    success = True,
                    status= MailCodeStatus.MISSMATCH
                )
        return MailCodeAcceptDTO(
            success = True,
            status = MailCodeStatus.EXPIRE
        )

    def set_pw_reset_code(
            self,
            user_id: UUID,
        ) -> MailStatusDTO:
            user = self.__user_repo.get_by_id(user_id)
            if user:
                exist_code = self.__redis.get(f'pw_reset: {user.mail}')
                if not exist_code:
                    code = f"{secrets.randbelow(1_000_000):06d}"
        
                    self.__smtp_client.send_mail(
                        MailBodyDTO(
                            recipient=user.mail,
                            mail = CODE_PW_RESET_TEMPLATE.format(code)
                        )
                    )
                    self.__redis.set_expiring(
                        key = f'pw_reset: {user.mail}',
                        value = code,
                        ttl_seconds=self.__email_code_expire_timeout
                    )
                    logger.debug(f'Code pw reset for mail {user.mail} is "{code}"')
                    return MailStatusDTO(
                        success = True,
                        status = MailStatus.CREATED
                    )
                return MailStatusDTO(
                    success = True,
                    status = MailStatus.EXIST
                )
            else:
                raise self.AuthenticationException(
                    f'User with id {user_id} do not exist'
                )
        
    def change_user_password(
        self,
        password_change_dto: PasswordChangeDTO
    ) -> PasswordChangeStatusDTO:
        user = self.__user_repo.get_by_id(password_change_dto.user_id)
        if user:
            exist_code = self.__redis.get(f'pw_reset: {user.mail}')
            if exist_code:
                if exist_code.decode("utf-8") == password_change_dto.accept_code:

                    self.__redis.remove(f'pw_reset: {user.mail}')

                    self.__user_repo.change_password(
                        user_id=password_change_dto.user_id,
                        password_hash=hash_password(password_change_dto.new_password)
                    )

                    return PasswordChangeStatusDTO(
                        change_success = True,
                        code_status    = MailCodeStatus.ACCEPTED
                    )
                return PasswordChangeStatusDTO(
                        change_success = False,
                        code_status= MailCodeStatus.MISSMATCH
                    )
            return PasswordChangeStatusDTO(
                change_success = False,
                code_status = MailCodeStatus.EXPIRE
            )
        else:
            raise self.AuthenticationException(
                f'User with id {password_change_dto.user_id} do not exist'
            )

    def get_user_public(
        self,
        user_mail: str
    ) ->  UserPublicDTO | None: 
        user = self.__user_repo.get_by_mail(
            mail=user_mail  
        )
        return UserPublicDTO(
            user_id=user.id,
            user_name=user.user_name,
            s3_logo_link=user.s3_logo_link
        ) if user else None

    # ---- хранилище файлов пользователя: /user/s3 ----------------------------

    def list_user_files(self, current_user: UserDTO) -> list[S3FileDTO]:
        """Глобальный каталог файлов пользователя (сквозной по всем датасетам)."""
        return self.__s3_file_repo.list_by_user(current_user.id)

    def get_file(self, current_user: UserDTO, file_id: UUID) -> S3FileDTO:
        s3_file = self.__s3_file_repo.get_by_id(file_id)
        if s3_file is None:
            raise self.NotFoundException(f'File {file_id} not found')
        self.__assert_access(current_user, s3_file.user_id)
        return s3_file

    def delete_file_entirely(self, current_user: UserDTO, file_id: UUID) -> None:
        """Полное удаление файла из хранилища пользователя.

        Каскад `ON DELETE CASCADE` убирает все `Markup` этого файла во всех
        датасетах (файл исчезает и у остальных пользователей, если он был
        расшарен), затем удаляется объект в S3. Это отличается от удаления из
        датасета, где снимается лишь одна ссылка.
        """
        s3_file = self.__s3_file_repo.get_by_id(file_id)
        if s3_file is None:
            raise self.NotFoundException(f'File {file_id} not found')
        self.__assert_access(current_user, s3_file.user_id)

        ref = self.__s3_file_repo.delete_file(file_id)
        if ref is not None:
            self.__safe_remove_object(ref)

    def __validate_image_payload(
        self,
        filename:  str | None,
        data:      bytes,
        mime_type: str | None
    ) -> str:
        """Проверяет загружаемое изображение и возвращает его расширение.

        Общая валидация для изображений датасета и аватара пользователя.
        """
        if not data:
            raise self.ValidationException('Uploaded file is empty')

        if len(data) > MAX_UPLOAD_BYTES:
            raise self.ValidationException(
                f'File is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB'
            )

        if mime_type is not None and not mime_type.startswith('image/'):
            raise self.ValidationException(
                f'Only images can be uploaded, got "{mime_type}"'
            )

        extension = pathlib.Path(filename or '').suffix.lower()
        if extension not in ALLOWED_IMAGE_EXT:
            raise self.ValidationException(
                f'Unsupported image extension "{extension}". '
                f'Allowed: {", ".join(sorted(ALLOWED_IMAGE_EXT))}'
            )
        return extension

    def get_deploy_image_link(self, current_user: UserDTO) -> DeployLinkDTO:
        """Прямая ссылка на образ ОС. Пока один ключ на всех авторизованных."""
        return DeployLinkDTO(
            url=self.__S3_IMG_MOUKUP,
            filename='radxa-cm5-io_bookworm_kde_b3.output.img.xz'
        )

    def get_deploy_agent_link(self, current_user: UserDTO) -> DeployLinkDTO:
        """Прямая ссылка на установщик локального агента."""
        return DeployLinkDTO(
            url=self.__S3_LOCAL_SERVICE_MOUKUP_DOWNLOAD_LINK,
            filename='RadxaFlashAgent.exe'
        )

    def __presign_deploy_object(
        self,
        current_user: UserDTO,
        s3_key: str,
        code: str,
        message: str,
    ) -> DeployLinkDTO:
        key = s3_key.strip()
        if not key:
            raise self.NotFoundException(f'{code}: {message}')

        filename = pathlib.PurePosixPath(key).name or key
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=DEPLOY_LINK_TTL_SEC)
        try:
            url = self.__s3_client.get_https_url(self.__s3_bucket, key, expires_in=DEPLOY_LINK_TTL_SEC)
        except Exception as e:
            logger.warning(f'Deploy presign failed for {key}: {e}')
            raise self.StorageException(f'Не удалось выдать ссылку на {filename}')

        logger.info(f'Deploy link for user {current_user.id}: {filename}')
        return DeployLinkDTO(url=self.__S3_LOCAL_SERVICE_MOUKUP_DOWNLOAD_LINK, filename=filename, expires_at=expires_at)

    def __put_object(self, s3_key: str, data: bytes, mime_type: str | None) -> S3ObjectDTO:
        """Загрузка объекта в бакет изображений; сбой хранилища — StorageException."""
        try:
            return self.__s3_client.upload_bytes(self.__s3_bucket, s3_key, data, content_type=mime_type)
        except Exception as e:
            logger.error(f'S3 upload failed for key {s3_key}: {e}')
            raise self.StorageException(f'Upload to storage failed: {e}') from e

    def __safe_remove_object(self, ref: S3ObjectRefDTO) -> None:
        """Удаление объекта (или всех объектов под префиксом) в S3 без срыва основной операции."""
        bucket = ref.bucket or (
            self.__s3_models_bucket if ref.content_type is ContentType.MODEL else self.__s3_bucket
        )
        try:
            if ref.is_prefix:
                self.__s3_client.delete_prefix(bucket, ref.key)
            else:
                self.__s3_client.delete_object(bucket, ref.key)
        except Exception as e:
            logger.warning(f'Object s3://{bucket}/{ref.key} left in S3, delete failed: {e}')


    
