from .base_repo import BaseRepo
from src.db.models.project_label import ProjectLabel, MAX_PROJECT_LABELS
from src.dto.label_dto import ProjectLabelDTO

from sqlalchemy.exc import IntegrityError
from uuid import UUID

class ProjectLabelRepo(BaseRepo):

    _model = ProjectLabel

    def create_label(
        self,
        project_id:  UUID,
        label_name:  str,
        label_color: str,
    ) -> ProjectLabelDTO:
        """Создаёт класс проекта.

        `label_index` назначается автоматически: берётся наименьший свободный
        индекс в диапазоне [0, MAX_PROJECT_LABELS). Лимит и выбор индекса
        выполняются в одной сессии с вставкой, чтобы не разъезжались
        параллельные запросы.
        """
        with self._db_ses_maker.get_session() as ses:
            used_indexes = {
                row[0] for row in
                ses.query(ProjectLabel.label_index)
                   .filter(ProjectLabel.project_id == project_id)
                   .all()
            }

            if len(used_indexes) >= MAX_PROJECT_LABELS:
                raise self.RepoException(
                    f'Project already has the maximum of {MAX_PROJECT_LABELS} labels'
                )

            label_index = next(
                i for i in range(MAX_PROJECT_LABELS) if i not in used_indexes
            )

            label = ProjectLabel(
                project_id  = project_id,
                label_name  = label_name,
                label_index = label_index,
                label_color = label_color,
            )
            ses.add(label)
            try:
                ses.flush()
            except IntegrityError as e:
                raise self.EntityAlreadyExistsException(
                    f'Label "{label_name}" is already used in this project'
                ) from e
            return ProjectLabelDTO.model_validate(label)

    def update_label(
        self,
        label_id:    UUID,
        label_name:  str,
        label_color: str,
    ) -> ProjectLabelDTO:
        """Обновляет имя и цвет. `label_index` не меняется — на него ссылается разметка."""
        with self._db_ses_maker.get_session() as ses:
            label = ses.get(ProjectLabel, label_id)
            if label is None:
                raise self.EntityNotFoundException(
                    f'Label {label_id} does not exist'
                )

            label.label_name  = label_name
            label.label_color = label_color

            try:
                ses.flush()
            except IntegrityError as e:
                raise self.EntityAlreadyExistsException(
                    f'Label "{label_name}" is already used in this project'
                ) from e
            return ProjectLabelDTO.model_validate(label)

    def get_by_id(self, label_id: UUID) -> ProjectLabelDTO | None:
        with self._db_ses_maker.get_session() as ses:
            label = ses.get(ProjectLabel, label_id)
            return ProjectLabelDTO.model_validate(label) if label else None

    def list_by_project(self, project_id: UUID) -> list[ProjectLabelDTO]:
        with self._db_ses_maker.get_session() as ses:
            labels = (
                ses.query(ProjectLabel)
                   .filter(ProjectLabel.project_id == project_id)
                   .order_by(ProjectLabel.label_index)
                   .all()
            )
            return [ProjectLabelDTO.model_validate(l) for l in labels]

    def list_indexes(self, project_id: UUID) -> set[int]:
        """Индексы классов проекта — для проверки category_id в разметке."""
        with self._db_ses_maker.get_session() as ses:
            return {
                row[0] for row in
                ses.query(ProjectLabel.label_index)
                   .filter(ProjectLabel.project_id == project_id)
                   .all()
            }

    def delete_label(self, label_id: UUID) -> bool:
        with self._db_ses_maker.get_session() as ses:
            label = ses.get(ProjectLabel, label_id)
            if label is None:
                return False
            ses.delete(label)
            return True
