from uuid import UUID

from sqlalchemy import Connection, func, inspect, select, text
from sqlalchemy.orm import Session

from src.db.models.form_model import FormModel
from src.dto.form_dto import FormCreateDTO, FormDTO

from .base_repo import BaseRepo


class FormRepo(BaseRepo):
    _model = FormModel

    def create_table(self, connection: Connection | None = None) -> None:
        # Restore the form name on databases that ran the previous schema change.
        if connection is not None:
            inspector = inspect(connection)
            if inspector.has_table('forms'):
                columns = {column['name']: column for column in inspector.get_columns('forms')}
                if 'title' in columns and 'name' not in columns:
                    connection.execute(text('ALTER TABLE forms RENAME COLUMN title TO name'))
                requirements = columns.get('requirements')
                if requirements and not requirements['nullable'] and requirements['default'] is None:
                    connection.execute(text("ALTER TABLE forms ALTER COLUMN requirements SET DEFAULT ''"))
        super().create_table(connection)

    def create(self, data: FormCreateDTO) -> FormDTO:
        return self._insert(data, FormDTO)

    def get_by_id(self, form_id: UUID) -> FormDTO:
        return self._get(form_id, FormDTO)

    def list_all(self, session: Session) -> list[FormDTO]:
        statement = select(FormModel).order_by(FormModel.created_at, FormModel.id)
        return [FormDTO.model_validate(form) for form in session.scalars(statement)]

    def create_in_session(self, session: Session, name: str) -> FormDTO:
        form = FormModel(name=name)
        session.add(form)
        session.flush()
        return FormDTO.model_validate(form)

    def update(self, session: Session, form_id: UUID, name: str | None, fields_changed: bool) -> FormDTO:
        form = session.get(FormModel, form_id, with_for_update=True)
        if form is None:
            raise self.EntityNotFoundException(f'Form {form_id} does not exist')
        if name is not None:
            form.name = name
        if name is not None or fields_changed:
            form.updated_at = func.now()
        session.flush()
        return FormDTO.model_validate(form)
