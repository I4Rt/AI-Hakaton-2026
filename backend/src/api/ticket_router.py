from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from src.api.auth import get_current_user
from src.depends import get_data_service
from src.dto.ticket_dto import TicketListResponseDTO, TicketResponseDTO, TicketUpdateDTO
from src.services.data_service import DataService


ticket_router = APIRouter(prefix='/tickets', tags=['Тикеты'], dependencies=[Depends(get_current_user)])


@ticket_router.get('')
def list_tickets(service: Annotated[DataService, Depends(get_data_service)]) -> TicketListResponseDTO:
    return TicketListResponseDTO(route='/tickets', success=True, tickets=service.list_tickets())


@ticket_router.post('/{ticket_id}')
def update_ticket(
    ticket_id: UUID,
    data: TicketUpdateDTO,
    service: Annotated[DataService, Depends(get_data_service)],
) -> TicketResponseDTO:
    ticket = service.update_ticket(ticket_id, data)
    return TicketResponseDTO(route='/tickets/{ticket_id}', success=True, ticket=ticket)
