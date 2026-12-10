
from collections import defaultdict
from collections.abc import Mapping, Sequence
from contextlib import contextmanager
from uuid import UUID

from loguru import logger
from pydantic import JsonValue, TypeAdapter, ValidationError
from sqlalchemy.exc import DataError, SQLAlchemyError
from sqlalchemy.orm import Session

from src.clients.hesk_client import MAX_HESK_BODY_BYTES, encode_hesk_payload
from src.db.db_client import DBSessionMaker
from src.db.repos.form_field_repo import FormFieldRepo
from src.db.repos.form_repo import FormRepo
from src.db.repos.hesk_delivery_repo import HeskDeliveryRepo
from src.db.repos.repo_protocol import RepoProtocol
from src.db.repos.system_setting_repo import SystemSettingRepo
from src.db.repos.ticket_attachment_repo import TicketAttachmentRepo
from src.db.repos.ticket_repo import TicketRepo
from src.dto.form_dto import (
    FormCreateDTO, FormDTO, FormFieldCreateDTO, FormFieldDTO, FormUpdateDTO,
    FormWithFieldsCreateDTO, FormWithFieldsDTO,
)
from src.dto.system_setting_dto import SystemSettingDTO
from src.dto.ticket_attachment_dto import TicketAttachmentCreateDTO, TicketAttachmentDTO
from src.dto.ticket_dto import (
    TicketCreateDTO, TicketDTO, TicketListItemDTO, TicketOptionDTO, TicketSubmissionCreateDTO, TicketUpdateDTO,
)
from src.tools.hesk_ticket import ticket_from_hesk, ticket_to_hesk

from .hesk_delivery_service import build_hesk_payload
from .service_protocol import ServiceProtocol


TICKET_STATUSES = 'ticket_statuses'
TICKET_PRIORITIES = 'ticket_priorities'
TICKET_CATEGORIES = 'ticket_categories'
TICKET_OPTION_DEFAULTS: dict[str, JsonValue] = {
    TICKET_STATUSES: {
        '0': 'Новый',
        '1': 'Ожидает ответа сотрудника',
        '2': 'Ожидает ответа клиента',
        '3': 'Выполнен',
        '4': 'В работе',
        '5': 'На паузе',
    },
    TICKET_PRIORITIES: {'0': 'Критический', '1': 'Высокий', '2': 'Средний', '3': 'Низкий'},
    TICKET_CATEGORIES: {},
}
_ticket_option_names = TypeAdapter(dict[int, str])


def _ticket_option_name(names: dict[int, str], option_id: int | None) -> str | None:
    if option_id is None:
        return None
    return names.get(option_id, f'Неизвестно ({option_id})')


class DataService(ServiceProtocol):
    def __init__(
        self,
        form_repo: FormRepo,
        form_field_repo: FormFieldRepo,
        ticket_repo: TicketRepo,
        ticket_attachment_repo: TicketAttachmentRepo,
        system_setting_repo: SystemSettingRepo,
        db_session_maker: DBSessionMaker,
        hesk_delivery_repo: HeskDeliveryRepo | None = None,
    ):
        self._forms = form_repo
        self._fields = form_field_repo
        self._tickets = ticket_repo
        self._attachments = ticket_attachment_repo
        self._settings = system_setting_repo
        self._db_session_maker = db_session_maker
        self._hesk_deliveries = hesk_delivery_repo

    def on_startup_initialization(self) -> None:
        logger.info('DataService: initialized.')

    def create_form(self, data: FormCreateDTO) -> FormDTO:
        with self._storage():
            return self._forms.create(data)

    def get_form(self, form_id: UUID) -> FormDTO:
        with self._storage():
            return self._forms.get_by_id(form_id)

    def create_form_field(self, data: FormFieldCreateDTO) -> FormFieldDTO:
        with self._storage():
            return self._fields.create(data)

    def list_form_fields(self, form_id: UUID) -> list[FormFieldDTO]:
        with self._storage():
            return self._fields.list_by_form(form_id)

    def list_forms(self) -> list[FormWithFieldsDTO]:
        with self._storage(), self._db_session_maker.get_session(isolation_level='REPEATABLE READ') as session:
            forms = self._forms.list_all(session)
            if not forms:
                return []
            fields: dict[UUID, list[FormFieldDTO]] = defaultdict(list)
            for field in self._fields.list_by_forms(session, [form.id for form in forms]):
                fields[field.form_id].append(field)
            return [FormWithFieldsDTO(**form.model_dump(), fields=fields[form.id]) for form in forms]

    def create_form_with_fields(self, data: FormWithFieldsCreateDTO) -> FormWithFieldsDTO:
        with self._storage(), self._db_session_maker.get_session() as session:
            form = self._forms.create_in_session(
                session,
                FormCreateDTO(name=data.name, requirements=data.requirements, descriptions=data.descriptions),
            )
            self._fields.add_fields(session, form.id, data.fields)
            fields = self._fields.list_by_forms(session, [form.id])
            result = FormWithFieldsDTO(**form.model_dump(), fields=fields)
        logger.info(f'Form {form.id} created.')
        return result

    def update_form(self, form_id: UUID, data: FormUpdateDTO) -> FormWithFieldsDTO:
        with self._storage(), self._db_session_maker.get_session() as session:
            form = self._forms.update(session, form_id, data)
            if data.fields is not None:
                self._fields.replace_fields(session, form.id, data.fields)
            fields = self._fields.list_by_forms(session, [form.id])
            result = FormWithFieldsDTO(**form.model_dump(), fields=fields)
        logger.info(f'Form {form.id} updated.')
        return result

    def delete_form(self, form_id: UUID) -> None:
        with self._storage(), self._db_session_maker.get_session() as session:
            self._forms.delete(session, form_id)

    def create_ticket(self, data: TicketCreateDTO) -> TicketDTO:
        with self._storage():
            return self._tickets.create(data)

    def submit_ticket(self, submission: TicketSubmissionCreateDTO) -> TicketDTO:
        data = TicketCreateDTO(**submission.model_dump())
        if self._hesk_deliveries is None:
            return self.create_ticket(data)
        with self._storage(), self._db_session_maker.get_session() as session:
            ticket = self._tickets.create_in_session(session, data)
            payload = build_hesk_payload(ticket)
            try:
                body = encode_hesk_payload(payload)
            except ValueError as exc:
                raise self.ValidationException('Ticket contains data that cannot be sent as JSON') from exc
            if len(body) > MAX_HESK_BODY_BYTES:
                raise self.ValidationException('Ticket exceeds the HESK bridge request size limit')
            self._hesk_deliveries.enqueue(session, ticket.id, payload)
            return ticket

    def get_ticket(self, ticket_id: UUID) -> TicketDTO:
        with self._storage():
            return self._tickets.get_by_id(ticket_id)

    def list_tickets(self) -> list[TicketListItemDTO]:
        with self._storage(), self._db_session_maker.get_session(isolation_level='REPEATABLE READ') as session:
            tickets = self._tickets.list_all(session)
            if not tickets:
                return []

            names = self._load_ticket_option_names(session, (TICKET_STATUSES, TICKET_PRIORITIES, TICKET_CATEGORIES))
            return [
                TicketListItemDTO(
                    **ticket.model_dump(exclude={'status', 'priority', 'category'}),
                    status=_ticket_option_name(names[TICKET_STATUSES], ticket.status),
                    priority=_ticket_option_name(names[TICKET_PRIORITIES], ticket.priority),
                    category=_ticket_option_name(names[TICKET_CATEGORIES], ticket.category),
                )
                for ticket in tickets
            ]

    def list_ticket_statuses(self) -> list[TicketOptionDTO]:
        return self._list_ticket_options(TICKET_STATUSES)

    def list_ticket_priorities(self) -> list[TicketOptionDTO]:
        return self._list_ticket_options(TICKET_PRIORITIES)

    def list_ticket_categories(self) -> list[TicketOptionDTO]:
        return self._list_ticket_options(TICKET_CATEGORIES)

    def _list_ticket_options(self, key: str) -> list[TicketOptionDTO]:
        with self._storage(), self._db_session_maker.get_session() as session:
            names = self._load_ticket_option_names(session, (key,))[key]
            return [TicketOptionDTO(id=option_id, name=name) for option_id, name in sorted(names.items())]

    def _load_ticket_option_names(self, session: Session, keys: Sequence[str]) -> dict[str, dict[int, str]]:
        values = self._settings.get_values(session, keys)
        names = {}
        for key in keys:
            try:
                names[key] = _ticket_option_names.validate_python(values.get(key, {}))
            except ValidationError as exc:
                raise self.StorageException(f'Invalid ticket options in system setting {key}') from exc
        return names

    def update_ticket(self, ticket_id: UUID, data: TicketUpdateDTO) -> TicketDTO:
        with self._storage():
            ticket = self._tickets.update(ticket_id, data)
        logger.info(f'Ticket {ticket_id} updated.')
        return ticket

    def delete_ticket(self, ticket_id: UUID) -> None:
        with self._storage(), self._db_session_maker.get_session() as session:
            if self._hesk_deliveries is not None:
                # The HESK worker locks the delivery row before updating the ticket.
                self._hesk_deliveries.complete(session, ticket_id)
            self._tickets.delete(session, ticket_id)

    def import_hesk_ticket(
        self,
        row: Mapping[str, object],
        form_id: UUID | None = None,
        form_data: dict[str, JsonValue] | None = None,
    ) -> TicketDTO:
        try:
            data = ticket_from_hesk(row, form_id, form_data)
        except ValueError as exc:
            raise self.ValidationException('Invalid HESK ticket row') from exc
        return self.create_ticket(data)

    def export_hesk_ticket(self, hesk_id: int) -> dict[str, JsonValue]:
        with self._storage():
            return ticket_to_hesk(self._tickets.get_by_hesk_id(hesk_id))

    def create_ticket_attachment(self, data: TicketAttachmentCreateDTO) -> TicketAttachmentDTO:
        with self._storage():
            return self._attachments.create(data)

    def list_ticket_attachments(self, ticket_id: UUID) -> list[TicketAttachmentDTO]:
        with self._storage():
            return self._attachments.list_by_ticket(ticket_id)

    def get_system_setting(self, key: str) -> SystemSettingDTO:
        with self._storage():
            return self._settings.get_by_key(key)

    def set_system_setting(self, key: str, value: JsonValue) -> SystemSettingDTO:
        with self._storage():
            return self._settings.set_value(key, value)

    @contextmanager
    def _storage(self):
        try:
            yield
        except RepoProtocol.EntityNotFoundException as exc:
            raise self.NotFoundException(str(exc)) from exc
        except RepoProtocol.EntityAlreadyExistsException as exc:
            raise self.AlreadyExistsException(str(exc)) from exc
        except DataError as exc:
            raise self.ValidationException('Invalid database value') from exc
        except (RepoProtocol.RepoException, SQLAlchemyError) as exc:
            raise self.StorageException('Database operation failed') from exc
