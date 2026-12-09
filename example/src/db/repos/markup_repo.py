from .base_repo import BaseRepo
from src.db.models.markup_model import MarkupModel, EMPTY_MARKUP
from src.db.models.s3_file_model import S3FileModel
from src.dto.markup_dto import MarkupItemDTO
from src.dto.s3_file_dto import S3FileDTO, S3ObjectRefDTO
from src.dto.training_dto import DatasetItemDTO
from src.tools.content_type import ContentType
from src.tools.markup_type import MarkupType

from sqlalchemy.exc import IntegrityError
from sqlalchemy import func
from uuid import UUID

class MarkupRepo(BaseRepo):
    """Разметка = членство файла в датасете (см. ARCHITECTURE.md, 6.3)."""

    _model = MarkupModel

    @staticmethod
    def __to_item(markup: MarkupModel, s3_link: str) -> MarkupItemDTO:
        return MarkupItemDTO(
            id          = markup.id,
            s3_file_id  = markup.s3_file_id,
            dataset_id  = markup.dataset_id,
            labels_json = markup.labels_json,
            markup_type = markup.markup_type,
            created_at  = markup.created_at,
            updated_at  = markup.updated_at,
            s3_link     = s3_link
        )

    def create_file_with_markup(
        self,
        user_id:      UUID,
        dataset_id:   UUID,
        s3_link:      str,
        s3_key:       str,
        s3_posix:     str,
        s3_bucket:    str | None = None,
        content_type: ContentType = ContentType.IMAGE,
        markup_type:  MarkupType = MarkupType.TRAIN
    ) -> tuple[S3FileDTO, UUID]:
        """Регистрирует загруженный файл и сразу добавляет его в датасет.

        Обе записи создаются в одной транзакции: иначе при сбое остался бы
        S3FileModel, не принадлежащий ни одному датасету. Разметка пустая.
        """
        with self._db_ses_maker.get_session() as ses:
            s3_file = S3FileModel(
                user_id      = user_id,
                s3_link      = s3_link,
                s3_key       = s3_key,
                s3_posix     = s3_posix,
                s3_bucket    = s3_bucket,
                content_type = content_type
            )
            ses.add(s3_file)
            try:
                ses.flush()
            except IntegrityError as e:
                raise self.EntityAlreadyExistsException(
                    f'File with key "{s3_key}" already exists'
                ) from e

            markup = MarkupModel(
                dataset_id  = dataset_id,
                s3_file_id  = s3_file.id,
                labels_json = dict(EMPTY_MARKUP),
                markup_type = markup_type
            )
            ses.add(markup)
            try:
                ses.flush()
            except IntegrityError as e:
                raise self.EntityAlreadyExistsException(
                    'This file is already attached to the dataset'
                ) from e

            return S3FileDTO.model_validate(s3_file), markup.id

    def list_by_dataset(
            self, 
            dataset_id: UUID,
            limit:        int | None,
            offset:       int,
        ) -> list[MarkupItemDTO]:
        """Состав датасета: по записи на каждое изображение вместе с разметкой."""
        with self._db_ses_maker.get_session() as ses:
            query = (
                ses.query(MarkupModel, S3FileModel.s3_link)
                .join(S3FileModel, MarkupModel.s3_file_id == S3FileModel.id)
                .filter(MarkupModel.dataset_id == dataset_id)
                .order_by(MarkupModel.created_at, MarkupModel.id)
                .offset(offset)
            )

            if limit is not None:
                query = query.limit(limit)

            rows = query.all()
            return [self.__to_item(markup, s3_link) for markup, s3_link in rows]

    def list_training_items(self, dataset_id: UUID) -> list[DatasetItemDTO]:
        """Состав датасета для сервиса обучения: ключ объекта + COCO-разметка + часть выборки.

        Путь — это `s3_key` объекта в бакете изображений: сервис обучения читает
        его с общего POSIX-диска VersityGW.
        """
        with self._db_ses_maker.get_session() as ses:
            rows = (
                ses.query(S3FileModel.s3_key, MarkupModel.labels_json, MarkupModel.markup_type)
                   .join(MarkupModel, MarkupModel.s3_file_id == S3FileModel.id)
                   .filter(MarkupModel.dataset_id == dataset_id)
                   .all()
            )
            return [
                DatasetItemDTO(path=s3_key, markup=labels_json or {}, markup_type=markup_type)
                for s3_key, labels_json, markup_type in rows
            ]

    # --- адресация изображения в датасете по паре (dataset_id, s3_file_id) ----
    # Изображение внутри датасета уникально по (dataset_id, s3_file_id)
    # (ограничение uq_markup_dataset_file), поэтому отдельный markup_id в API не
    # нужен: разметка адресуется через file_id.

    def get_by_dataset_file(
        self,
        dataset_id: UUID,
        s3_file_id: UUID
    ) -> MarkupItemDTO | None:
        with self._db_ses_maker.get_session() as ses:
            row = self.__query_dataset_file(ses, dataset_id, s3_file_id)
            return self.__to_item(row[0], row[1]) if row else None

    def update_labels_by_dataset_file(
        self,
        dataset_id:  UUID,
        s3_file_id:  UUID,
        labels_json: dict
    ) -> MarkupItemDTO | None:
        with self._db_ses_maker.get_session() as ses:
            row = self.__query_dataset_file(ses, dataset_id, s3_file_id)
            if row is None:
                return None
            markup, s3_link = row
            markup.labels_json = labels_json
            ses.flush()
            return self.__to_item(markup, s3_link)

    def update_markup_type_by_dataset_file(
        self,
        dataset_id:  UUID,
        s3_file_id:  UUID,
        markup_type: MarkupType
    ) -> MarkupItemDTO | None:
        with self._db_ses_maker.get_session() as ses:
            row = self.__query_dataset_file(ses, dataset_id, s3_file_id)
            if row is None:
                return None
            markup, s3_link = row
            markup.markup_type = markup_type
            ses.flush()
            return self.__to_item(markup, s3_link)

    def delete_from_dataset_by_file(
        self,
        dataset_id: UUID,
        s3_file_id: UUID
    ) -> tuple[bool, S3ObjectRefDTO | None]:
        """Убирает изображение из датасета по правилам 6.3, в одной транзакции.

        Если на S3FileModel ссылается более одного Markup — удаляется только
        Markup выбранного датасета. Если ссылка единственная — удаляются и
        Markup, и S3FileModel.

        Возвращает (удалено, объект) — координаты отдаются, когда объект нужно
        удалить и из самого S3 (уже после коммита транзакции).
        """
        with self._db_ses_maker.get_session() as ses:
            markup = (
                ses.query(MarkupModel)
                   .filter(
                       MarkupModel.dataset_id == dataset_id,
                       MarkupModel.s3_file_id == s3_file_id
                   )
                   .one_or_none()
            )
            if markup is None:
                return False, None

            links_count = (
                ses.query(func.count(MarkupModel.id))
                   .filter(MarkupModel.s3_file_id == s3_file_id)
                   .scalar()
            )

            ses.delete(markup)

            if links_count > 1:
                return True, None

            s3_file = ses.get(S3FileModel, s3_file_id)
            if s3_file is None:
                return True, None

            ref = S3ObjectRefDTO(bucket=s3_file.s3_bucket, key=s3_file.s3_key)
            ses.delete(s3_file)
            return True, ref

    def get_dataset_size(
        self,
        dataset_id: UUID
    ) -> int:
        with self._db_ses_maker.get_session() as ses:
            links_count = (
                ses.query(func.count(MarkupModel.id))
                    .filter(MarkupModel.dataset_id == dataset_id)
                    .scalar()
            )
            return links_count

    @staticmethod
    def __query_dataset_file(ses, dataset_id: UUID, s3_file_id: UUID):
        return (
            ses.query(MarkupModel, S3FileModel.s3_link)
               .join(S3FileModel, MarkupModel.s3_file_id == S3FileModel.id)
               .filter(
                   MarkupModel.dataset_id == dataset_id,
                   MarkupModel.s3_file_id == s3_file_id
               )
               .one_or_none()
        )
