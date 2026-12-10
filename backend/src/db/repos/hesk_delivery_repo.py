from datetime import datetime, timedelta, timezone
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from src.db.models.hesk_delivery_model import HeskDeliveryModel

from .base_repo import BaseRepo


class HeskDeliveryRepo(BaseRepo):
    _model = HeskDeliveryModel

    def enqueue(self, session: Session, ticket_id: UUID, payload: dict[str, JsonValue]) -> None:
        session.add(HeskDeliveryModel(ticket_id=ticket_id, payload=payload))

    def next_due(self, session: Session) -> tuple[UUID, dict[str, JsonValue]] | None:
        statement = (
            select(HeskDeliveryModel.ticket_id, HeskDeliveryModel.payload)
            .where(HeskDeliveryModel.next_attempt_at <= func.now())
            .order_by(HeskDeliveryModel.next_attempt_at, HeskDeliveryModel.ticket_id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        row = session.execute(statement).first()
        return (row.ticket_id, row.payload) if row is not None else None

    def defer(self, session: Session, ticket_id: UUID) -> None:
        session.execute(
            update(HeskDeliveryModel).where(HeskDeliveryModel.ticket_id == ticket_id)
            .values(next_attempt_at=datetime.now(timezone.utc) + timedelta(minutes=5))
        )

    def complete(self, session: Session, ticket_id: UUID) -> None:
        session.execute(delete(HeskDeliveryModel).where(HeskDeliveryModel.ticket_id == ticket_id))
