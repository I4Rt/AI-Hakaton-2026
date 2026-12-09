from uuid import UUID

from sqlalchemy import select

from src.db.models.ticket_attachment_model import TicketAttachmentModel
from src.dto.ticket_attachment_dto import TicketAttachmentCreateDTO, TicketAttachmentDTO

from .base_repo import BaseRepo


class TicketAttachmentRepo(BaseRepo):
    _model = TicketAttachmentModel

    def create(self, data: TicketAttachmentCreateDTO) -> TicketAttachmentDTO:
        return self._insert(data, TicketAttachmentDTO)

    def list_by_ticket(self, ticket_id: UUID) -> list[TicketAttachmentDTO]:
        statement = (
            select(TicketAttachmentModel)
            .where(TicketAttachmentModel.ticket_id == ticket_id)
            .order_by(TicketAttachmentModel.created_at, TicketAttachmentModel.id)
        )
        with self._db_ses_maker.get_session() as session:
            return [TicketAttachmentDTO.model_validate(attachment) for attachment in session.scalars(statement)]
