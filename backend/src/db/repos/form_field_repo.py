from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db.models.form_field_model import FormFieldModel
from src.dto.form_dto import FormFieldCreateDTO, FormFieldDTO, FormFieldInputDTO, FormFieldUpdateDTO

from .base_repo import BaseRepo


class FormFieldRepo(BaseRepo):
    _model = FormFieldModel

    def create(self, data: FormFieldCreateDTO) -> FormFieldDTO:
        return self._insert(data, FormFieldDTO)

    def list_by_form(self, form_id: UUID) -> list[FormFieldDTO]:
        with self._db_ses_maker.get_session() as session:
            return self.list_by_forms(session, [form_id])

    def list_by_forms(self, session: Session, form_ids: list[UUID]) -> list[FormFieldDTO]:
        statement = (
            select(FormFieldModel)
            .where(FormFieldModel.form_id.in_(form_ids))
            .order_by(FormFieldModel.position, FormFieldModel.id)
        )
        return [FormFieldDTO.model_validate(field) for field in session.scalars(statement)]

    def add_fields(self, session: Session, form_id: UUID, data: list[FormFieldInputDTO]) -> None:
        session.add_all(FormFieldModel(form_id=form_id, **field.model_dump()) for field in data)

    def replace_fields(self, session: Session, form_id: UUID, data: list[FormFieldUpdateDTO]) -> None:
        statement = select(FormFieldModel).where(FormFieldModel.form_id == form_id)
        existing = {field.id: field for field in session.scalars(statement)}

        for field in data:
            values = field.model_dump(exclude={'id'})
            if field.id is None:
                session.add(FormFieldModel(form_id=form_id, **values))
                continue

            entity = existing.pop(field.id, None)
            if entity is None:
                raise self.EntityNotFoundException(f'Form field {field.id} does not exist in form {form_id}')
            for name, value in values.items():
                setattr(entity, name, value)

        for removed in existing.values():
            session.delete(removed)
