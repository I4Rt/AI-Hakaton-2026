from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from src.db.models.ticket_model import TicketModel
from src.dto.ticket_dto import TicketCreateDTO, TicketDTO, TicketUpdateDTO

from .base_repo import BaseRepo


class TicketRepo(BaseRepo):
    _model = TicketModel

    def create(self, data: TicketCreateDTO) -> TicketDTO:
        return self._insert(data, TicketDTO)

    def create_in_session(self, session: Session, data: TicketCreateDTO) -> TicketDTO:
        return self._insert_in_session(session, data, TicketDTO)

    def set_hesk_reference(self, session: Session, ticket_id: UUID, hesk_id: int, trackid: str) -> None:
        session.execute(
            update(TicketModel).where(TicketModel.id == ticket_id)
            .values(hesk_id=hesk_id, trackid=trackid)
        )

    def get_by_id(self, ticket_id: UUID) -> TicketDTO:
        return self._get(ticket_id, TicketDTO)

    def delete(self, session: Session, ticket_id: UUID) -> None:
        self._delete(session, ticket_id)

    def list_all(self, session: Session) -> list[TicketDTO]:
        statement = select(TicketModel).order_by(TicketModel.created_at.desc(), TicketModel.id)
        return [TicketDTO.model_validate(ticket) for ticket in session.scalars(statement)]

    def update(self, ticket_id: UUID, data: TicketUpdateDTO) -> TicketDTO:
        changes = data.model_dump(exclude_unset=True)
        if not changes:
            return self.get_by_id(ticket_id)

        statement = (
            update(TicketModel)
            .where(TicketModel.id == ticket_id)
            .values(**changes)
            .returning(TicketModel)
        )
        with self._write_session() as session:
            ticket = session.scalar(statement)
            if ticket is None:
                raise self.EntityNotFoundException(f'Ticket {ticket_id} does not exist')
            return TicketDTO.model_validate(ticket)

    def get_by_hesk_id(self, hesk_id: int) -> TicketDTO:
        statement = select(TicketModel).where(TicketModel.hesk_id == hesk_id)
        with self._db_ses_maker.get_session() as session:
            ticket = session.scalar(statement)
            if ticket is None:
                raise self.EntityNotFoundException(f'HESK ticket {hesk_id} does not exist')
            return TicketDTO.model_validate(ticket)
