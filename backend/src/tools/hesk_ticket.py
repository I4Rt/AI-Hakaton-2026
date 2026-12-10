from collections.abc import Mapping
from uuid import UUID

from pydantic import JsonValue
from pydantic_core import to_jsonable_python

from src.dto.ticket_dto import TicketCreateDTO, TicketDTO


_HESK_COLUMNS = {
    'id': 'hesk_id',
    'trackid': 'trackid',
    'subject': 'subject',
    'message': 'message',
    'message_html': 'message_html',
    'name': 'u_name',
    'email': 'u_email',
    'category': 'category',
    'priority': 'priority',
    'status': 'status',
}
_REQUESTER_ALIASES = {'name': 'u_name', 'email': 'u_email'}


def ticket_from_hesk(
    row: Mapping[str, object],
    form_id: UUID | None = None,
    form_data: dict[str, JsonValue] | None = None,
) -> TicketCreateDTO:
    """Keep unmapped columns under their original names, including custom fields."""
    if row.get('id') is None:
        raise ValueError('HESK ticket id is required')

    raw = to_jsonable_python(dict(row))
    values = {}
    for source, field in _HESK_COLUMNS.items():
        alias = _REQUESTER_ALIASES.get(source)
        if source in raw:
            values[field] = raw[source]
        elif alias in raw:
            values[field] = raw[alias]

    ticket = TicketCreateDTO(
        **values,
        form_id=form_id,
        form_data=form_data if form_data is not None else {},
        hesk_data=raw,
    )
    for source, field in _HESK_COLUMNS.items():
        if source not in raw or _REQUESTER_ALIASES.get(source) in raw:
            continue
        value = raw[source]
        normalized = getattr(ticket, field)
        if value is not None and type(value) is type(normalized) and value == normalized:
            ticket.hesk_data.pop(source)
    return ticket


def ticket_to_hesk(ticket: TicketDTO) -> dict[str, JsonValue]:
    """Reconstruct the original HESK column names and JSON-compatible values."""
    row = {}
    for source, field in _HESK_COLUMNS.items():
        value = getattr(ticket, field)
        if value is not None and _REQUESTER_ALIASES.get(source) not in ticket.hesk_data:
            row[source] = value
    row.update(ticket.hesk_data)
    return row
