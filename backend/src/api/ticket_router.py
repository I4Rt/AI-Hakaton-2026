from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status

from src.api.auth import get_current_user
from src.depends import get_data_service
from src.dto.api_core_dto import BaseResponseDTO
from src.dto.ticket_dto import (
    TicketCategoriesResponseDTO, TicketListResponseDTO, TicketPrioritiesResponseDTO,
    TicketResponseDTO, TicketStatusesResponseDTO, TicketSubmissionCreateDTO, TicketUpdateDTO,
)
from src.services.data_service import DataService


ticket_router = APIRouter(prefix='/tickets', tags=['Тикеты'], dependencies=[Depends(get_current_user)])


@ticket_router.get('')
def list_tickets(service: Annotated[DataService, Depends(get_data_service)]) -> TicketListResponseDTO:
    return TicketListResponseDTO(route='/tickets', success=True, tickets=service.list_tickets())


@ticket_router.post('', status_code=status.HTTP_201_CREATED)
def create_ticket(
    data: TicketSubmissionCreateDTO,
    service: Annotated[DataService, Depends(get_data_service)],
) -> TicketResponseDTO:
    ticket = service.submit_ticket(data)
    return TicketResponseDTO(route='/tickets', success=True, ticket=ticket)


@ticket_router.get('/statuses')
def list_ticket_statuses(service: Annotated[DataService, Depends(get_data_service)]) -> TicketStatusesResponseDTO:
    return TicketStatusesResponseDTO(route='/tickets/statuses', success=True, statuses=service.list_ticket_statuses())


@ticket_router.get('/priorities')
def list_ticket_priorities(service: Annotated[DataService, Depends(get_data_service)]) -> TicketPrioritiesResponseDTO:
    return TicketPrioritiesResponseDTO(
        route='/tickets/priorities', success=True, priorities=service.list_ticket_priorities(),
    )


@ticket_router.get('/categories')
def list_ticket_categories(service: Annotated[DataService, Depends(get_data_service)]) -> TicketCategoriesResponseDTO:
    return TicketCategoriesResponseDTO(
        route='/tickets/categories', success=True, categories=service.list_ticket_categories(),
    )


@ticket_router.post('/{ticket_id}')
def update_ticket(
    ticket_id: UUID,
    data: TicketUpdateDTO,
    service: Annotated[DataService, Depends(get_data_service)],
) -> TicketResponseDTO:
    ticket = service.update_ticket(ticket_id, data)
    return TicketResponseDTO(route='/tickets/{ticket_id}', success=True, ticket=ticket)


@ticket_router.delete('/{ticket_id}')
def delete_ticket(
    ticket_id: UUID,
    service: Annotated[DataService, Depends(get_data_service)],
) -> BaseResponseDTO:
    service.delete_ticket(ticket_id)
    return BaseResponseDTO(route='/tickets/{ticket_id}', success=True)
