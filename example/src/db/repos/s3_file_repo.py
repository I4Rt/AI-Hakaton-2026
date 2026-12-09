from .base_repo import BaseRepo
from src.db.models.s3_file_model import S3FileModel
from src.dto.s3_file_dto import S3FileDTO, S3ObjectRefDTO
from src.tools.content_type import ContentType

from sqlalchemy.exc import IntegrityError
from uuid import UUID

class S3FileRepo(BaseRepo):

    _model = S3FileModel

    def create_file(
        self,
        user_id:      UUID,
        s3_link:      str,
        s3_key:       str,
        s3_posix:     str,
        s3_bucket:    str | None = None,
        content_type: ContentType = ContentType.IMAGE
    ) -> S3FileDTO:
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
            return S3FileDTO.model_validate(s3_file)

    def get_by_id(self, file_id: UUID) -> S3FileDTO | None:
        with self._db_ses_maker.get_session() as ses:
            s3_file = ses.get(S3FileModel, file_id)
            return S3FileDTO.model_validate(s3_file) if s3_file else None

    def list_by_user(self, user_id: UUID) -> list[S3FileDTO]:
        """Все объекты пользователя — глобальный каталог его хранилища."""
        with self._db_ses_maker.get_session() as ses:
            files = (
                ses.query(S3FileModel)
                   .filter(S3FileModel.user_id == user_id)
                   .order_by(S3FileModel.created_at)
                   .all()
            )
            return [S3FileDTO.model_validate(f) for f in files]

    def replace_model_checkpoint(
        self,
        s3_file_id: UUID | None,
        key: str,
        bucket: str,
        s3_link: str,
        s3_posix: str,
        user_id: UUID,  # При вызове передавать model.user_id
    ) -> S3FileDTO | None:
        with self._db_ses_maker.get_session() as ses:
            try:
                if s3_file_id is not None:
                    old_file = ses.get(S3FileModel, s3_file_id)

                    if old_file is None:
                        return None

                    ses.delete(old_file)
                    ses.flush()

                s3_file = S3FileModel(
                    user_id      = user_id,
                    s3_link      = s3_link,
                    s3_key       = key,
                    s3_posix     = s3_posix,
                    s3_bucket    = bucket,
                    content_type = ContentType.MODEL
                )

                ses.add(s3_file)
                ses.flush()

            except IntegrityError as e:
                raise self.EntityAlreadyExistsException(
                    f'Failed to replace checkpoint with key "{key}"'
                ) from e

            return S3FileDTO.model_validate(s3_file)

    def delete_file(self, file_id: UUID) -> S3ObjectRefDTO | None:
        """Удаляет запись файла. Возвращает координаты объекта для последующей чистки в S3."""
        with self._db_ses_maker.get_session() as ses:
            s3_file = ses.get(S3FileModel, file_id)
            if s3_file is None:
                return None
            ref = S3ObjectRefDTO(
                bucket=s3_file.s3_bucket, key=s3_file.s3_key, content_type=s3_file.content_type
            )
            ses.delete(s3_file)
            return ref
