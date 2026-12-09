from datetime import datetime, timezone
from unittest import TestCase
from uuid import uuid4

from src.dto.ticket_dto import TicketDTO
from src.tools.hesk_ticket import ticket_from_hesk, ticket_to_hesk


class HeskTicketTest(TestCase):
    def test_round_trip_of_136_columns(self):
        source = {
            'id': 42,
            'trackid': '123-ABC',
            'subject': 'Тема',
            'message': 'Текст',
            'message_html': '<p>Текст</p>',
            'name': 'Пользователь',
            'email': 'test@example.com',
            'category': 4,
            'priority': 2,
            'status': 0,
            'dt': '2026-01-01 10:00:00',
            'lastchange': '0000-00-00 00:00:00',
            **{f'custom{i}': f'Значение {i}' for i in range(1, 101)},
            **{f'extra_{i}': i for i in range(24)},
        }

        ticket = self._convert(source)

        self.assertEqual(len(source), 136)
        self.assertEqual(ticket.hesk_id, 42)
        self.assertEqual(ticket.u_name, source['name'])
        self.assertEqual(ticket.hesk_data['custom100'], source['custom100'])
        self.assertNotIn('subject', ticket.hesk_data)
        self.assertEqual(ticket_to_hesk(ticket), source)

    def test_optional_columns_aliases_and_mysql_values(self):
        source = {
            'id': '0042',
            'subject': 'Тема',
            'name': 'Из HESK',
            'u_name': 'Из экспорта',
            'u_email': 'test@example.com',
            'message_html': None,
            'dt': datetime(2026, 1, 1, 10),
        }

        ticket = self._convert(source)

        self.assertEqual(ticket.hesk_id, 42)
        self.assertEqual(ticket.u_name, 'Из HESK')
        self.assertEqual(ticket.u_email, 'test@example.com')
        self.assertEqual(ticket_to_hesk(ticket), dict(source, dt='2026-01-01T10:00:00'))

    def _convert(self, source: dict) -> TicketDTO:
        now = datetime.now(timezone.utc)
        return TicketDTO(
            **ticket_from_hesk(source).model_dump(),
            id=uuid4(),
            created_at=now,
            updated_at=now,
        )
