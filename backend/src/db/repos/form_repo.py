from uuid import UUID

from sqlalchemy import Connection, func, inspect, select, text
from sqlalchemy.orm import Session

from src.db.models.form_model import FormModel
from src.dto.form_dto import FormCreateDTO, FormDTO

from .base_repo import BaseRepo


class FormRepo(BaseRepo):
    _model = FormModel

    def create_table(self, connection: Connection | None = None) -> None:
        # Rename legacy columns before the base repository adds missing ones.
        if connection is not None:
            inspector = inspect(connection)
            if inspector.has_table('forms'):
                columns = {column['name'] for column in inspector.get_columns('forms')}
                if 'name' in columns and 'title' not in columns:
                    connection.execute(text('ALTER TABLE forms RENAME COLUMN name TO title'))
                if 'description' in columns and 'requirements' not in columns:
                    connection.execute(text('ALTER TABLE forms RENAME COLUMN description TO requirements'))
        super().create_table(connection)

    def create(self, data: FormCreateDTO) -> FormDTO:
        return self._insert(data, FormDTO)

    def get_by_id(self, form_id: UUID) -> FormDTO:
        return self._get(form_id, FormDTO)

    def list_all(self, session: Session) -> list[FormDTO]:
        statement = select(FormModel).order_by(FormModel.created_at, FormModel.id)
        return [FormDTO.model_validate(form) for form in session.scalars(statement)]

    def create_in_session(self, session: Session, title: str, requirements: str) -> FormDTO:
        form = FormModel(title=title, requirements=requirements)
        session.add(form)
        session.flush()
        return FormDTO.model_validate(form)

    def update(
        self,
        session: Session,
        form_id: UUID,
        *,
        title: str | None,
        requirements: str | None,
        fields_changed: bool,
    ) -> FormDTO:
        form = session.get(FormModel, form_id, with_for_update=True)
        if form is None:
            raise self.EntityNotFoundException(f'Form {form_id} does not exist')
        if title is not None:
            form.title = title
        if requirements is not None:
            form.requirements = requirements
        if title is not None or requirements is not None or fields_changed:
            form.updated_at = func.now()
        session.flush()
        return FormDTO.model_validate(form)
