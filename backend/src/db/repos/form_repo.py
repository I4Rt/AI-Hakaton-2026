from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.db.models.form_model import FormModel
from src.dto.form_dto import FormCreateDTO, FormDTO

from .base_repo import BaseRepo


class FormRepo(BaseRepo):
    _model = FormModel

    def create(self, data: FormCreateDTO) -> FormDTO:
        return self._insert(data, FormDTO)

    def get_by_id(self, form_id: UUID) -> FormDTO:
        return self._get(form_id, FormDTO)

    def list_all(self, session: Session) -> list[FormDTO]:
        statement = select(FormModel).order_by(FormModel.created_at, FormModel.id)
        return [FormDTO.model_validate(form) for form in session.scalars(statement)]

    def create_in_session(self, session: Session, name: str, description: str) -> FormDTO:
        form = FormModel(name=name, description=description)
        session.add(form)
        session.flush()
        return FormDTO.model_validate(form)

    def update(
        self,
        session: Session,
        form_id: UUID,
        name: str | None,
        description: str | None,
        fields_changed: bool,
    ) -> FormDTO:
        form = session.get(FormModel, form_id, with_for_update=True)
        if form is None:
            raise self.EntityNotFoundException(f'Form {form_id} does not exist')
        if name is not None:
            form.name = name
        if description is not None:
            form.description = description
        if name is not None or description is not None or fields_changed:
            form.updated_at = func.now()
        session.flush()
        return FormDTO.model_validate(form)
