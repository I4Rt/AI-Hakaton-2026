from .base_repo import BaseRepo
from src.db.models.detection_model import DetectionModel
from src.db.models.s3_file_model import S3FileModel
from src.db.models.user_model import UserModel
from src.dto.training_dto import DetectionModelDTO
from src.dto.s3_file_dto import S3FileLinksDTO, S3ObjectRefDTO
from src.dto.training_gate_dto import TrainingGateRequestDTO
from src.tools.content_type import ContentType
from src.tools.model_type import ModelType
from src.tools.trainer_type import TrainerType
from src.tools.train_mode_preset import TRAIN_PRESET_EPOCHS
from src.tools.training_mode import TrainingMode
from src.tools.training_status import TrainingStatus, STATIC_TRAINING_STATUSES

from sqlalchemy import inspect, text
from loguru import logger
from datetime import datetime, timezone
from typing import Any
from uuid import UUID
import json

def release_models_storage(ses, models: list[DetectionModel]) -> list[S3ObjectRefDTO]:
    """Готовит удаление моделей: убирает строки их файлов весов и отдаёт объекты к удалению из S3.

    Вызывается внутри транзакции удаления датасета/проекта/пользователя — сами
    модели затем уходят каскадом. Прогон модели целиком (`{model_id}/run/...`:
    веса, результаты, графики) удаляется по префиксу `{model_id}/` в бакете
    моделей; файл весов вне этого префикса — отдельной ссылкой.
    """
    refs: list[S3ObjectRefDTO] = []
    for model in models:
        prefix = f'{model.id}/'
        refs.append(S3ObjectRefDTO(key=prefix, content_type=ContentType.MODEL, is_prefix=True))
        if model.s3_file_id is None:
            continue
        s3_file = ses.get(S3FileModel, model.s3_file_id)
        if s3_file is None:
            continue
        if not s3_file.s3_key.startswith(prefix):
            refs.append(S3ObjectRefDTO(
                bucket=s3_file.s3_bucket, key=s3_file.s3_key, content_type=ContentType.MODEL
            ))
        ses.delete(s3_file)
    return refs


class DetectionModelRepo(BaseRepo):
    """Обученные модели — они же задачи обучения (метрики, статус, эпохи, файл весов).

    Модель создаётся при постановке обучения (`create_model`) и обновляется
    после каждого этапа из обратной очереди (`apply_stage`).
    """

    _model = DetectionModel

    def create_table(self) -> None:
        self.__migrate_legacy_schema()
        self.__backfill_epochs_target()
        super().create_table()

    def __migrate_legacy_schema(self) -> None:
        """Переводит `detection_model` с отдельной задачей обучения на объединённую схему.

        Прежняя схема: `detection_model.training_task_id` → `training_task_model`.
        Модель получает id, владельца и гиперпараметры своей задачи (id задачи —
        `task_id` у сервиса обучения и каталог прогона в бакете моделей).
        Таблицы `training_task_model` / `training_task_dataset` больше не
        используются и остаются в БД нетронутыми.
        """
        engine = self._db_engine_holder.get_engine()
        inspector = inspect(engine)
        if not inspector.has_table(DetectionModel.__tablename__):
            return
        columns = {c['name'] for c in inspector.get_columns(DetectionModel.__tablename__)}
        if 'training_task_id' not in columns:
            return

        with engine.begin() as connection:
            for statement in (
                'ALTER TABLE detection_model ADD COLUMN IF NOT EXISTS user_id UUID',
                'ALTER TABLE detection_model ADD COLUMN IF NOT EXISTS train_params JSONB',
                'UPDATE detection_model m SET id = t.id, user_id = t.user_id, train_params = t.train_params '
                'FROM training_task_model t WHERE t.id = m.training_task_id',
                'DELETE FROM detection_model WHERE user_id IS NULL',
                'ALTER TABLE detection_model ALTER COLUMN user_id SET NOT NULL',
                'ALTER TABLE detection_model ADD CONSTRAINT detection_model_user_id_fkey '
                'FOREIGN KEY (user_id) REFERENCES user_model (id) ON DELETE CASCADE',
                'CREATE INDEX IF NOT EXISTS ix_detection_model_user_id ON detection_model (user_id)',
                'ALTER TABLE detection_model DROP COLUMN training_task_id',
            ):
                connection.execute(text(statement))
        logger.info('Table "detection_model" migrated to the merged training task schema.')

    def __backfill_epochs_target(self) -> None:
        """Делает `epochs_target` обязательной в уже существующей таблице.

        Раньше `NULL` означал «длина из пресета режима». Такие строки один раз
        получают рекомендованное число эпох пресета своего `train_mode`, после
        чего колонке ставится NOT NULL. Новые таблицы сразу создаются с NOT NULL.
        """
        engine = self._db_engine_holder.get_engine()
        inspector = inspect(engine)
        if not inspector.has_table(DetectionModel.__tablename__):
            return
        columns = {c['name']: c for c in inspector.get_columns(DetectionModel.__tablename__)}
        column = columns.get('epochs_target')
        if column is None or not column.get('nullable'):
            return
        with engine.begin() as connection:
            for mode, epochs in TRAIN_PRESET_EPOCHS.items():
                connection.execute(
                    text(
                        'UPDATE detection_model SET epochs_target = :epochs '
                        'WHERE epochs_target IS NULL AND train_mode::text = :mode'
                    ),
                    {'epochs': epochs, 'mode': mode.value},
                )
            connection.execute(text(
                'ALTER TABLE detection_model ALTER COLUMN epochs_target SET NOT NULL'
            ))
        logger.info('Column "detection_model.epochs_target" is filled from presets and NOT NULL.')

    @staticmethod
    def __to_dto(model: DetectionModel, s3_file: S3FileModel | None) -> DetectionModelDTO:
        """Собирает DTO модели."""
        return DetectionModelDTO(
            id              = model.id,
            user_id         = model.user_id,
            dataset_id      = model.dataset_id,
            model_type      = model.model_type,
            train_type      = model.train_type,
            train_mode      = model.train_mode,
            train_params    = model.train_params,
            status          = model.status,
            epochs_done     = model.epochs_done,
            epochs_target   = model.epochs_target,
            tokens_spent    = model.tokens_spent,
            metrics = json.loads(model.metrics) if model.metrics else None,
            metrics_history = model.metrics_history or [],
            s3_file_id      = model.s3_file_id,
            s3_bucket       = s3_file.s3_bucket if s3_file else None,
            s3_key          = s3_file.s3_key    if s3_file else None,
            s3_link         = s3_file.s3_link   if s3_file else None,
            s3_posix        = s3_file.s3_posix  if s3_file else None,
            created_at      = model.created_at,
            updated_at      = model.updated_at,
            last_action_id  = model.last_action_id,
        )

    @staticmethod
    def __query(ses):
        return (
            ses.query(DetectionModel, S3FileModel)
               .outerjoin(S3FileModel, S3FileModel.id == DetectionModel.s3_file_id)
        )

    def __get(self, ses, model_id: UUID) -> DetectionModelDTO | None:
        row = self.__query(ses).filter(DetectionModel.id == model_id).one_or_none()
        return self.__to_dto(*row) if row else None

    def create_model(
        self,
        user_id:        UUID,
        dataset_id:     UUID,
        model_type:     ModelType,
        train_type:     TrainerType,
        train_mode:     TrainingMode,
        epochs:         int,
        last_action_id: UUID,
        train_params:   dict[str, Any] | None = None,
        tokens_spent:   int = 0
    ) -> DetectionModelDTO:
        with self._db_ses_maker.get_session() as ses:
            model = DetectionModel(
                user_id        = user_id,
                dataset_id     = dataset_id,
                model_type     = model_type,
                train_type     = train_type,
                train_mode     = train_mode,
                train_params   = train_params if train_params is not None else {},
                status         = TrainingStatus.QUEUED,
                epochs_target  = epochs,
                tokens_spent   = tokens_spent,
                last_action_id = last_action_id
            )
            ses.add(model)
            ses.flush()
            return self.__get(ses, model.id)

    def update_model(
            self,
            model_id:       UUID,
            train_type:     TrainerType,
            train_mode:     TrainingMode,
            target_epochs:  int,
            epoch_done:     int,
            last_action_id: UUID,
            train_params:   dict[str, Any] | None = None,
            tokens_spent:   int = 0,
        ) -> DetectionModelDTO:
            with self._db_ses_maker.get_session() as ses:
                model = ses.query(DetectionModel).filter(
                    DetectionModel.id == model_id
                ).one_or_none()
                
                model.epochs_target  = target_epochs
                model.epochs_done    = epoch_done
                model.tokens_spent   = tokens_spent
                model.train_type     = train_type
                model.train_mode     = train_mode
                model.last_action_id = last_action_id
                model.train_params   = train_params if train_params is not None else {}
                
                ses.add(model)
                ses.flush()
                return self.__get(ses, model.id)

    def update_model_by_chunk(
            self,
            model_id:         UUID,
            last_epoch:       int,
            s3_file_id:       UUID,
            metrics:          str,
            status:           TrainingStatus|None = None
        ) -> DetectionModelDTO | None:
            with self._db_ses_maker.get_session() as ses:
                model = ses.query(DetectionModel).filter(
                    DetectionModel.id == model_id
                ).one_or_none()

                if model is None:
                    return
                
                model.epochs_done      = last_epoch
                model.s3_file_id       = s3_file_id
                model.metrics          = metrics

                if status:
                    model.status = status
                
                ses.add(model)
                ses.flush()
                return self.__get(ses, model.id)

    def get_by_id(self, model_id: UUID) -> DetectionModelDTO | None:
        with self._db_ses_maker.get_session() as ses:
            return self.__get(ses, model_id)

    def get_by_id_in_dataset(self, model_id: UUID, dataset_id: UUID) -> DetectionModelDTO | None:
        with self._db_ses_maker.get_session() as ses:
            row = (
                self.__query(ses)
                    .filter(DetectionModel.id == model_id)
                    .filter(DetectionModel.dataset_id == dataset_id)
                    .one_or_none()
            )
            return self.__to_dto(*row) if row else None

    def list_by_dataset(self, dataset_id: UUID) -> list[DetectionModelDTO]:
        with self._db_ses_maker.get_session() as ses:
            rows = (
                self.__query(ses)
                    .filter(DetectionModel.dataset_id == dataset_id)
                    .order_by(DetectionModel.created_at)
                    .all()
            )
            return [self.__to_dto(*row) for row in rows]

    def list_by_user(self, user_id: UUID) -> list[DetectionModelDTO]:
        with self._db_ses_maker.get_session() as ses:
            rows = (
                self.__query(ses)
                    .filter(DetectionModel.user_id == user_id)
                    .order_by(DetectionModel.created_at)
                    .all()
            )
            return [self.__to_dto(*row) for row in rows]

    def set_status(
        self, 
        model_id: UUID, 
        status: TrainingStatus, 
        last_action_id:UUID | None
    ) -> DetectionModelDTO | None:
        with self._db_ses_maker.get_session() as ses:
            model = ses.get(DetectionModel, model_id)
            if model is None:
                return None
            model.status = status
            
            if last_action_id:
                model.last_action_id = last_action_id

            ses.flush()
            return self.__get(ses, model_id)

    def refund_tokens(self, model_id: UUID) -> tuple[int, int] | None:
        """Возвращает владельцу затраченную на модель стоимость и обнуляет `tokens_spent`.

        Строка модели блокируется до конца транзакции, поэтому повторный
        вызов (дубль события, гонка) вернёт 0 и баланс не изменит.
        Возвращает (возвращено, новый_остаток) или None, если нет модели/владельца.
        """
        with self._db_ses_maker.get_session() as ses:
            model = (
                ses.query(DetectionModel)
                   .filter(DetectionModel.id == model_id)
                   .with_for_update()
                   .one_or_none()
            )
            if model is None:
                return None
            user = ses.get(UserModel, model.user_id, with_for_update=True)
            if user is None:
                return None

            refunded = model.tokens_spent
            if refunded > 0:
                user.available_tokens = user.available_tokens + refunded
                model.tokens_spent    = 0
                ses.flush()
            return refunded, user.available_tokens

    def apply_stage(
        self,
        model_id:    UUID,
        stage_index: int,
        status:      TrainingStatus,
        metrics:     dict[str, Any] | None,
        checkpoint:  S3FileLinksDTO | None
    ) -> DetectionModelDTO | None:
        """Применяет результат одного этапа обучения — в одной транзакции.

        - чекпоинт регистрируется как `S3FileModel` (`content_type = MODEL`, владелец —
          владелец модели); файл ищется по ключу, т.к. от этапа к этапу сервис
          обучения перезаписывает тот же `last.pt`;
        - метрики последнего этапа заменяются, этап дописывается в историю;
        - `epochs_done` растёт только по успешным этапам: у `FAILED`
          `stage_index` — номер несостоявшегося этапа. После этого шлюз считает
          этап учтённым, поэтому токены списываются до вызова метода;
        - уже терминальный статус (например, `STOPPED_BY_USER`) не перетирается.

        Возвращает None, если модели нет (датасет удалён во время обучения).
        """
        with self._db_ses_maker.get_session() as ses:
            model = ses.get(DetectionModel, model_id)
            if model is None:
                return None

            if checkpoint is not None:
                s3_file = (
                    ses.query(S3FileModel)
                       .filter(S3FileModel.s3_key == checkpoint.key)
                       .one_or_none()
                )
                if s3_file is None:
                    s3_file = S3FileModel(
                        user_id      = model.user_id,
                        s3_key       = checkpoint.key,
                        content_type = ContentType.MODEL,
                    )
                    ses.add(s3_file)
                s3_file.s3_bucket = checkpoint.bucket
                s3_file.s3_link   = checkpoint.https_url
                s3_file.s3_posix  = checkpoint.posix_path
                ses.flush()
                model.s3_file_id = s3_file.id

            if status is not TrainingStatus.FAILED:
                model.epochs_done = max(model.epochs_done, stage_index)

            if model.status not in STATIC_TRAINING_STATUSES:
                model.status = status

            if metrics:
                model.metrics = metrics
                # Новый список, а не append: изменение JSONB на месте ORM не отслеживает.
                model.metrics_history = [
                    *(model.metrics_history or []),
                    {
                        'stage_index': stage_index,
                        'metrics':     metrics,
                        'at':          datetime.now(timezone.utc).isoformat(),
                    },
                ]

            ses.flush()
            return self.__get(ses, model_id)
