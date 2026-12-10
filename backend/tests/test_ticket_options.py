import unittest
from contextlib import nullcontext
from datetime import datetime, timezone
from unittest.mock import Mock
from uuid import uuid4

from src.dto.ticket_dto import TicketDTO, TicketListResponseDTO
from src.services.data_service import DataService


class TicketOptionsTest(unittest.TestCase):
    def test_list_uses_current_database_names(self):
        now = datetime.now(timezone.utc)
        ticket = TicketDTO(id=uuid4(), subject='Example', created_at=now, updated_at=now, status=3, priority=0, category=4)
        old_ticket = ticket.model_copy(update={'id': uuid4(), 'status': None, 'category': 9})
        tickets = Mock()
        tickets.list_all.return_value = [ticket, old_ticket]
        values = {
            'ticket_statuses': {'3': 'Resolved', '0': 'New'},
            'ticket_priorities': {'0': 'Critical'},
            'ticket_categories': {'4': 'Support'},
        }
        settings = Mock()
        settings.get_values.side_effect = lambda session, keys: {key: values[key] for key in keys}
        sessions = Mock()
        sessions.get_session.return_value = nullcontext(Mock())
        service = DataService(Mock(), Mock(), tickets, Mock(), settings, sessions)

        self.assertEqual([(option.id, option.name) for option in service.list_ticket_statuses()], [(0, 'New'), (3, 'Resolved')])
        self.assertEqual([option.name for option in service.list_ticket_priorities()], ['Critical'])
        self.assertEqual([option.name for option in service.list_ticket_categories()], ['Support'])

        values['ticket_categories']['4'] = 'IT Support'
        response = TicketListResponseDTO(route='/tickets', success=True, tickets=service.list_tickets())
        current, old = response.model_dump(mode='json')['tickets']
        self.assertEqual((current['status'], current['priority'], current['category']), ('Resolved', 'Critical', 'IT Support'))
        self.assertIsNone(old['status'])
        self.assertEqual(old['category'], 'Неизвестно (9)')
        self.assertEqual((ticket.status, ticket.priority, ticket.category), (3, 0, 4))
