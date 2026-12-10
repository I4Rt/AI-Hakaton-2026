from loguru import logger
from pydantic import JsonValue

from src.clients.hesk_client import HeskClient
from src.db.db_client import DBSessionMaker
from src.db.repos.hesk_delivery_repo import HeskDeliveryRepo
from src.db.repos.ticket_repo import TicketRepo
from src.dto.ticket_dto import TicketDTO

from .service_protocol import ServiceProtocol


def build_hesk_payload(ticket: TicketDTO) -> dict[str, JsonValue]:
    priority = ticket.priority if ticket.priority in (0, 1, 2, 3) else None
    metadata = ticket.model_dump(
        mode='json', include={'form_id', 'form_data', 'category', 'status', 'message_html'}, exclude_none=True,
    )
    if priority is None and ticket.priority is not None:
        metadata['priority'] = ticket.priority
    return {
        'source_id': str(ticket.id),
        'subject': ticket.subject,
        'message': ticket.message,
        'name': ticket.u_name,
        'email': ticket.u_email,
        'priority': priority,
        'metadata': metadata,
    }


class HeskDeliveryService(ServiceProtocol):
    def __init__(
        self, client: HeskClient, deliveries: HeskDeliveryRepo, tickets: TicketRepo, sessions: DBSessionMaker,
    ) -> None:
        self._client = client
        self._deliveries = deliveries
        self._tickets = tickets
        self._sessions = sessions

    def on_startup_initialization(self) -> None:
        self._client.on_startup_initialization()

    def deliver_next(self) -> bool:
        with self._sessions.get_session() as session:
            delivery = self._deliveries.next_due(session)
            if delivery is None:
                return False
            ticket_id, payload = delivery
            try:
                hesk_id, trackid = self._client.create_ticket(payload)
            except (self._client.ClientUnreachableException, self._client.BadClientResponceException) as exc:
                self._deliveries.defer(session, ticket_id)
                logger.warning(f'HESK delivery of ticket {ticket_id} deferred: {exc}')
                return True
            self._tickets.set_hesk_reference(session, ticket_id, hesk_id, trackid)
            self._deliveries.complete(session, ticket_id)
        logger.info(f'Ticket {ticket_id} delivered to HESK as {trackid}.')
        return True
