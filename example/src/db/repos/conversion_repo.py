from __future__ import annotations

from .base_repo import BaseRepo
from src.db.models.conversion_model import ConversionModel
from src.db.models.s3_file_model import S3FileModel

from src.dto.conversion_dto import ConversionModelDTO
from src.dto.s3_file_dto import S3FileLinksDTO, S3ObjectRefDTO
from src.dto.conversion_dto import ConversionResultDTO

from src.tools.content_type import ContentType
from src.tools.model_type import ModelType
from src.tools.trainer_type import TrainerType
from src.tools.train_mode_preset import TRAIN_PRESET_EPOCHS
from src.tools.training_mode import TrainingMode
from src.tools.training_status import TrainingStatus, STATIC_TRAINING_STATUSES
from src.tools.conversion_mode import ConversionMode, ConversionPlatform

from sqlalchemy import inspect, text
from loguru import logger
from datetime import datetime, timezone
from typing import Any
from uuid import UUID


# def release_conversation_storage(ses, models: list[ConversionRepo]) -> list[S3ObjectRefDTO]:
#     ...


class ConversionRepo(BaseRepo):
    """Обученные модели — они же задачи обучения (метрики, статус, эпохи, файл весов).

    Модель создаётся при постановке обучения (`create_model`) и обновляется
    после каждого этапа из обратной очереди (`apply_stage`).
    """

    _model = ConversionModel

    def create_table(self) -> None:
        super().create_table()

    @staticmethod
    def __to_dto(
        conversion: ConversionModel,
        s3_file:    S3FileModel | None,
    ) -> ConversionModelDTO:
        """Собирает DTO квантования. Файл RKNN до завершения конвертации отсутствует."""
        return ConversionModelDTO(
            id                    = conversion.id,
            user_id               = conversion.user_id,
            model_id              = conversion.model_id,
            model_type            = conversion.model_type,
            conversation_mode     = conversion.conversion_mode,
            conversation_platform = conversion.conversion_platform,
            created_at            = conversion.created_at,
            updated_at            = conversion.updated_at,
            is_healthy            = conversion.is_healthy,
            s3_file_id            = conversion.s3_file_id,
            s3_bucket             = s3_file.s3_bucket if s3_file else None,
            s3_key                = s3_file.s3_key    if s3_file else None,
            s3_link               = s3_file.s3_link   if s3_file else None,
            s3_posix              = s3_file.s3_posix  if s3_file else None,
        )

    @staticmethod
    def __query(ses):
        return (
            ses.query(ConversionModel, S3FileModel)
               .outerjoin(S3FileModel, S3FileModel.id == ConversionModel.s3_file_id)
        )

    def __get(self, ses, conversion_id: UUID) -> ConversionModelDTO | None:
        row = self.__query(ses).filter(ConversionModel.id == conversion_id).one_or_none()
        return self.__to_dto(*row) if row else None

    def create_model(
        self,
        user_id:              UUID,
        model_id:             UUID,
        model_type:           ModelType,
        conversion_mode:      ConversionMode,
        conversion_platform:  ConversionPlatform,
    ) -> ConversionModelDTO:
        with self._db_ses_maker.get_session() as ses:
            conversion = ConversionModel(
                user_id              = user_id,
                model_id             = model_id,
                model_type           = model_type,
                conversion_mode      = conversion_mode,
                conversion_platform  = conversion_platform,
            )
            ses.add(conversion)
            ses.flush()
            return self.__get(ses, conversion.id)

    def get_by_id(self, conersion_id: UUID) -> ConversionModelDTO | None:
        with self._db_ses_maker.get_session() as ses:
            return self.__get(ses, conersion_id)

    def get_full_by_id(
        self,
        conversion_id: UUID
    ) -> ConversionModelDTO | None:
        with self._db_ses_maker.get_session() as ses:
            row = (
                self.__query(ses)
                    .filter(ConversionModel.id == conversion_id)
                    .one_or_none()
            )
            if row:
                conversion, s3_file = row
                return self.__to_dto(conversion=conversion, s3_file=s3_file)
            return None

    def get_list_of_full_conversion_by_model_id(
            self,
            model_id: UUID
        ) -> list[ConversionModelDTO]:
            with self._db_ses_maker.get_session() as ses:
                row = self.__query(ses).filter(ConversionModel.model_id == model_id).all()
                return [self.__to_dto(*pair) for pair in row]

    def delete_conversion(self, conversion_id: UUID) -> None:
        with self._db_ses_maker.get_session() as ses:
            row = (
                self.__query(ses)
                    .filter(ConversionModel.id == conversion_id)
                    .one_or_none()
            )
            if row is None:
                return
            conversion, s3_file = row
            ses.delete(conversion)
            ses.flush()
            if s3_file is not None:
                ses.delete(s3_file)

    def update_conversion_status(
        self,
        conversion_result_dto: ConversionResultDTO
    ) -> ConversionModelDTO:
        with self._db_ses_maker.get_session() as ses:
            row = (
                self.__query(ses)
                   .filter(ConversionModel.id == conversion_result_dto.conversion_id)
                   .one_or_none()
            )
            if row is None:
                raise Exception(
                    f'Conversion with id {conversion_result_dto.conversion_id} not found'
                )

            conversion, s3_file = row
            conversion.is_healthy = conversion_result_dto.is_healthy
            conversion.updated_at = conversion_result_dto.updated_at

            # Файл уже привязан к задаче, либо пришёл готовый id, либо тот же ключ
            # уже есть в хранилище (s3_key уникален — как в apply_stage у весов).
            if s3_file is None and conversion_result_dto.s3_file_id is not None:
                s3_file = ses.get(S3FileModel, conversion_result_dto.s3_file_id)
            if s3_file is None and conversion_result_dto.s3_key:
                s3_file = (
                    ses.query(S3FileModel)
                       .filter(S3FileModel.s3_key == conversion_result_dto.s3_key)
                       .one_or_none()
                )

            has_s3_payload = any((
                conversion_result_dto.s3_key,
                conversion_result_dto.s3_bucket,
                conversion_result_dto.s3_link,
                conversion_result_dto.s3_posix,
            ))
            if s3_file is None and conversion_result_dto.s3_key:
                s3_file = S3FileModel(
                    user_id      = conversion.user_id,
                    s3_key       = conversion_result_dto.s3_key,
                    s3_link      = conversion_result_dto.s3_link or '',
                    s3_posix     = conversion_result_dto.s3_posix or '',
                    s3_bucket    = conversion_result_dto.s3_bucket,
                    content_type = ContentType.CONVERSION,
                )
                ses.add(s3_file)
            elif s3_file is not None and has_s3_payload:
                if conversion_result_dto.s3_key is not None:
                    s3_file.s3_key = conversion_result_dto.s3_key
                if conversion_result_dto.s3_bucket is not None:
                    s3_file.s3_bucket = conversion_result_dto.s3_bucket
                if conversion_result_dto.s3_link is not None:
                    s3_file.s3_link = conversion_result_dto.s3_link
                if conversion_result_dto.s3_posix is not None:
                    s3_file.s3_posix = conversion_result_dto.s3_posix

            if s3_file is not None:
                ses.flush()
                conversion.s3_file_id = s3_file.id

            ses.flush()
            return self.__get(ses, conversion.id)
