"""Контракт тела письма для `SMTPClient`.

Статусы отправки и ответы API живут в DTO того сервиса, который отправляет почту.
"""

from pydantic import BaseModel

class MailBodyDTO(BaseModel):
    recipient: str
    mail:      str
