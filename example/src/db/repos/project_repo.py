from .base_repo import BaseRepo
from src.db.models.project_model import ProjectModel
from src.db.models.dataset_model import DatasetModel
from src.db.models.markup_model import MarkupModel
from src.db.models.s3_file_model import S3FileModel
from src.db.models.detection_model import DetectionModel
from src.db.repos.detection_model_repo import release_models_storage
from src.dto.project_dto import ProjectDTO
from src.dto.s3_file_dto import S3ObjectRefDTO
from src.tools.ml_task import MLTask

from sqlalchemy.exc import IntegrityError
from uuid import UUID

class ProjectRepo(BaseRepo):

    _model = ProjectModel

    def create_project(
        self,
        user_id:      UUID,
        project_name: str,
        project_type: MLTask
    ) -> ProjectDTO:
        with self._db_ses_maker.get_session() as ses:
            project = ProjectModel(
                user_id      = user_id,
                project_name = project_name,
                project_type = project_type
            )
            ses.add(project)
            try:
                ses.flush()
            except IntegrityError as e:
                raise self.EntityAlreadyExistsException(
                    f'Project "{project_name}" already exists for this user'
                ) from e
            return ProjectDTO.model_validate(project)

    def get_by_id(self, project_id: UUID) -> ProjectDTO | None:
        with self._db_ses_maker.get_session() as ses:
            project = ses.get(ProjectModel, project_id)
            return ProjectDTO.model_validate(project) if project else None

    def list_by_user(self, user_id: UUID) -> list[ProjectDTO]:
        with self._db_ses_maker.get_session() as ses:
            projects = (
                ses.query(ProjectModel)
                   .filter(ProjectModel.user_id == user_id)
                   .order_by(ProjectModel.created_at)
                   .all()
            )
            return [ProjectDTO.model_validate(p) for p in projects]

    def rename_project(self, project_id: UUID, project_name: str) -> ProjectDTO | None:
        """Меняет только имя: project_type неизменяем после создания."""
        with self._db_ses_maker.get_session() as ses:
            project = ses.get(ProjectModel, project_id)
            if project is None:
                return None
            project.project_name = project_name
            try:
                ses.flush()
            except IntegrityError as e:
                raise self.EntityAlreadyExistsException(
                    f'Project "{project_name}" already exists for this user'
                ) from e
            return ProjectDTO.model_validate(project)

    def delete_project(self, project_id: UUID) -> tuple[bool, list[S3ObjectRefDTO]]:
        """Удаляет проект: классы, датасеты, разметка и модели уходят каскадом.

        Файлы, которые после этого не остаются ни в одном датасете, и прогоны
        моделей датасетов удаляются вместе с проектом — см. ARCHITECTURE.md 6.3.

        Возвращает (удалено, объекты, которые надо убрать из S3).
        """
        with self._db_ses_maker.get_session() as ses:
            project = ses.get(ProjectModel, project_id)
            if project is None:
                return False, []

            dataset_ids = [
                row[0] for row in
                ses.query(DatasetModel.id)
                   .filter(DatasetModel.project_id == project_id)
                   .all()
            ]

            orphans: list[S3ObjectRefDTO] = []
            if dataset_ids:
                file_ids = {
                    row[0] for row in
                    ses.query(MarkupModel.s3_file_id)
                       .filter(MarkupModel.dataset_id.in_(dataset_ids))
                       .distinct()
                       .all()
                }
                still_referenced = {
                    row[0] for row in
                    ses.query(MarkupModel.s3_file_id)
                       .filter(MarkupModel.s3_file_id.in_(file_ids))
                       .filter(MarkupModel.dataset_id.notin_(dataset_ids))
                       .distinct()
                       .all()
                } if file_ids else set()

                orphans = release_models_storage(
                    ses,
                    ses.query(DetectionModel).filter(DetectionModel.dataset_id.in_(dataset_ids)).all()
                )
                for file_id in file_ids - still_referenced:
                    s3_file = ses.get(S3FileModel, file_id)
                    if s3_file is not None:
                        orphans.append(S3ObjectRefDTO(bucket=s3_file.s3_bucket, key=s3_file.s3_key))
                        ses.delete(s3_file)

            ses.delete(project)
            return True, orphans
