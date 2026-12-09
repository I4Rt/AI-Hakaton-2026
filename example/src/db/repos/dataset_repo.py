from .base_repo import BaseRepo
from src.db.models.dataset_model import DatasetModel
from src.db.models.markup_model import MarkupModel
from src.db.models.s3_file_model import S3FileModel
from src.db.models.detection_model import DetectionModel
from src.db.repos.detection_model_repo import release_models_storage
from src.dto.dataset_dto import DatasetDTO
from src.dto.s3_file_dto import S3ObjectRefDTO

from sqlalchemy.exc import IntegrityError
from sqlalchemy import func
from uuid import UUID

class DatasetRepo(BaseRepo):

    _model = DatasetModel

    def create_dataset(
        self,
        project_id:   UUID,
        dataset_name: str
    ) -> DatasetDTO:
        with self._db_ses_maker.get_session() as ses:
            dataset = DatasetModel(
                project_id   = project_id,
                dataset_name = dataset_name
            )
            ses.add(dataset)
            try:
                ses.flush()
            except IntegrityError as e:
                raise self.EntityAlreadyExistsException(
                    f'Dataset "{dataset_name}" already exists in this project'
                ) from e
            return DatasetDTO.model_validate(dataset)

    def get_by_id(self, dataset_id: UUID) -> DatasetDTO | None:
        with self._db_ses_maker.get_session() as ses:
            dataset = ses.get(DatasetModel, dataset_id)
            return DatasetDTO.model_validate(dataset) if dataset else None

    def list_by_project(self, project_id: UUID) -> list[DatasetDTO]:
        with self._db_ses_maker.get_session() as ses:
            datasets = (
                ses.query(DatasetModel)
                   .filter(DatasetModel.project_id == project_id)
                   .order_by(DatasetModel.created_at)
                   .all()
            )
            return [DatasetDTO.model_validate(d) for d in datasets]

    def rename_dataset(self, dataset_id: UUID, dataset_name: str) -> DatasetDTO | None:
        with self._db_ses_maker.get_session() as ses:
            dataset = ses.get(DatasetModel, dataset_id)
            if dataset is None:
                return None
            dataset.dataset_name = dataset_name
            try:
                ses.flush()
            except IntegrityError as e:
                raise self.EntityAlreadyExistsException(
                    f'Dataset "{dataset_name}" already exists in this project'
                ) from e
            return DatasetDTO.model_validate(dataset)

    def touch(self, dataset_id: UUID) -> None:
        """Обновляет last_edit_time при изменении содержимого датасета."""
        with self._db_ses_maker.get_session() as ses:
            dataset = ses.get(DatasetModel, dataset_id)
            if dataset is not None:
                dataset.last_edit_time = func.now()

    def delete_dataset(self, dataset_id: UUID) -> tuple[bool, list[S3ObjectRefDTO]]:
        """Удаляет датасет вместе с его разметкой и обученными моделями.

        Файлы, для которых эта разметка была последней ссылкой, тоже удаляются —
        иначе они остались бы в хранилище, не принадлежа ни одному датасету
        (см. правило «нет Markup — нет файла», ARCHITECTURE.md 6.3). Модели
        датасета уходят каскадом, их прогоны — из бакета моделей целиком.

        Возвращает (удалено, объекты, которые надо убрать из S3).
        """
        with self._db_ses_maker.get_session() as ses:
            dataset = ses.get(DatasetModel, dataset_id)
            if dataset is None:
                return False, []

            file_ids = {
                row[0] for row in
                ses.query(MarkupModel.s3_file_id)
                   .filter(MarkupModel.dataset_id == dataset_id)
                   .distinct()
                   .all()
            }
            still_referenced = {
                row[0] for row in
                ses.query(MarkupModel.s3_file_id)
                   .filter(MarkupModel.s3_file_id.in_(file_ids))
                   .filter(MarkupModel.dataset_id != dataset_id)
                   .distinct()
                   .all()
            } if file_ids else set()

            orphans = release_models_storage(
                ses,
                ses.query(DetectionModel).filter(DetectionModel.dataset_id == dataset_id).all()
            )
            for file_id in file_ids - still_referenced:
                s3_file = ses.get(S3FileModel, file_id)
                if s3_file is not None:
                    orphans.append(S3ObjectRefDTO(bucket=s3_file.s3_bucket, key=s3_file.s3_key))
                    ses.delete(s3_file)

            ses.delete(dataset)
            return True, orphans
