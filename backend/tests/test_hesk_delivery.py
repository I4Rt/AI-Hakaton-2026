from contextlib import nullcontext
from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import Mock
from uuid import uuid4

from src.clients.hesk_client import HeskClient
from src.dto.ticket_dto import TicketDTO, TicketSubmissionCreateDTO
from src.services.data_service import DataService
from src.services.hesk_delivery_service import HeskDeliveryService


class HeskDeliveryTest(TestCase):
    def setUp(self):
        self.tickets = Mock()
        self.deliveries = Mock()
        self.session = Mock()
        self.sessions = Mock()
        self.sessions.get_session.return_value = nullcontext(self.session)

    def test_submit_enqueues_snapshot_and_import_does_not_enqueue(self):
        data_service = DataService(
            Mock(), Mock(), self.tickets, Mock(), Mock(), self.sessions, self.deliveries,
        )
        submission = TicketSubmissionCreateDTO(
            subject='Printer', message='Paper jam', u_email='test@example.com',
            category=8, priority=17, status=3, form_data={'room': '101'},
        )
        now = datetime.now(timezone.utc)
        ticket = TicketDTO(**submission.model_dump(), id=uuid4(), created_at=now, updated_at=now)
        self.tickets.create_in_session.return_value = ticket

        self.assertEqual(data_service.submit_ticket(submission), ticket)
        create_session, _ = self.tickets.create_in_session.call_args.args
        self.assertIs(create_session, self.session)
        self.deliveries.enqueue.assert_called_once_with(self.session, ticket.id, {
            'source_id': str(ticket.id),
            'subject': 'Printer',
            'message': 'Paper jam',
            'name': None,
            'email': 'test@example.com',
            'priority': None,
            'metadata': {'category': 8, 'priority': 17, 'status': 3, 'form_data': {'room': '101'}},
        })

        data_service.import_hesk_ticket({'id': 42, 'subject': 'Imported'})
        self.assertEqual(self.deliveries.enqueue.call_count, 1)

    def test_failed_delivery_is_deferred_then_saves_hesk_identifiers(self):
        ticket_id = uuid4()
        payload = {'source_id': str(ticket_id)}
        self.deliveries.next_due.return_value = (ticket_id, payload)
        client = HeskClient('http://127.0.0.1/bridge.php', 'a' * 64, 1)
        client.create_ticket = Mock(side_effect=[client.ClientUnreachableException(), (42, 'ABC-123-4567')])
        service = HeskDeliveryService(client, self.deliveries, self.tickets, self.sessions)

        self.assertTrue(service.deliver_next())
        self.deliveries.defer.assert_called_once_with(self.session, ticket_id)
        self.tickets.set_hesk_reference.assert_not_called()
        self.deliveries.complete.assert_not_called()

        self.assertTrue(service.deliver_next())
        self.tickets.set_hesk_reference.assert_called_once_with(self.session, ticket_id, 42, 'ABC-123-4567')
        self.deliveries.complete.assert_called_once_with(self.session, ticket_id)
        self.assertEqual([call.args for call in client.create_ticket.call_args_list], [(payload,), (payload,)])
