import json
from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import Mock
from uuid import uuid4

from src.clients.ollama_client import OllamaChatResult
from src.dto.form_dto import FormFieldDTO, FormWithFieldsDTO
from src.dto.ticket_dto import TicketDTO
from src.services.ai_agent_service import AiAgentService
from src.services.hesk_delivery_service import build_hesk_payload
from src.tools.promt_holder import data_block


class AiAgentTicketTest(TestCase):
    def test_chat_submits_all_fields_once_after_the_last_answer(self):
        now = datetime.now(timezone.utc)
        form_id, location_id, device_id, name_id, ticket_id = (uuid4() for _ in range(5))
        form = FormWithFieldsDTO(
            id=form_id, name='Printer problem', created_at=now, updated_at=now,
            fields=[
                FormFieldDTO(id=device_id, form_id=form_id, title='Device', requirements='Model', position=2),
                FormFieldDTO(id=location_id, form_id=form_id, title='Location', requirements='Room', position=1),
                FormFieldDTO(id=name_id, form_id=form_id, title='Имя', requirements='Requester name', position=3),
            ],
        )
        data_service = Mock()
        data_service.list_forms.return_value = [form]
        data_service.submit_ticket.side_effect = lambda data: TicketDTO(
            **data.model_dump(), id=ticket_id, created_at=now, updated_at=now,
        )

        def chat(messages, *, response_format):
            context = data_block(messages[0]['content'])
            if 'available_classes' in context:
                reply = {'accepted': True, 'class_name': form.name, 'new_question': ''}
            else:
                field = context['field_name']
                value = {'Location': 'Room 214', 'Device': 'LaserJet', 'Имя': 'Иван Петров'}[field]
                accepted = any(message['content'] == value for message in messages[1:])
                reply = {
                    'accepted': accepted, 'new_contents': value if accepted else '',
                    'new_question': '' if accepted else f'What is the {field.lower()}?',
                }
            return OllamaChatResult(json.dumps(reply), 0, 0, None, 0, 0, 0, 0)

        ollama = Mock()
        ollama.chat.side_effect = chat
        agent = AiAgentService(ollama, data_service, 0, 2, 4, 4, False)
        agent.on_startup_initialization()
        state, _ = agent.create_session()

        question = agent.process_message(state, 'The printer is broken')
        self.assertEqual(question.type, 'message')
        data_service.submit_ticket.assert_not_called()

        question = agent.process_message(state, 'Room 214')
        self.assertEqual(question.type, 'message')
        data_service.submit_ticket.assert_not_called()

        question = agent.process_message(state, 'LaserJet')
        self.assertEqual(question.type, 'message')
        data_service.submit_ticket.assert_not_called()

        completed = agent.process_message(state, 'Иван Петров')
        self.assertEqual(completed.type, 'completed')
        self.assertEqual(completed.ticket_id, ticket_id)
        data_service.submit_ticket.assert_called_once()
        submission = data_service.submit_ticket.call_args.args[0]
        self.assertEqual(submission.form_id, form_id)
        self.assertEqual(submission.subject, form.name)
        self.assertEqual(submission.u_name, 'Иван Петров')
        self.assertEqual(submission.message, 'Location: Room 214\nDevice: LaserJet\nИмя: Иван Петров')
        self.assertEqual(submission.form_data, {
            str(location_id): {'name': 'Location', 'value': 'Room 214'},
            str(device_id): {'name': 'Device', 'value': 'LaserJet'},
            str(name_id): {'name': 'Имя', 'value': 'Иван Петров'},
        })
        payload = build_hesk_payload(TicketDTO(
            **submission.model_dump(), id=ticket_id, created_at=now, updated_at=now,
        ))
        self.assertEqual(payload['name'], 'Иван Петров')
        self.assertEqual(payload['message'], submission.message)
        self.assertEqual(payload['metadata']['form_data'], submission.form_data)

        self.assertEqual(agent.process_message(state, 'Extra message').code, 'dialogue_finished')
        data_service.submit_ticket.assert_called_once()
