from collections.abc import Mapping, Sequence

from pydantic import JsonValue
from sqlalchemy import Connection, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from src.db.models.system_setting_model import SystemSettingModel
from src.dto.system_setting_dto import SystemSettingDTO

from .base_repo import BaseRepo


class SystemSettingRepo(BaseRepo):
    _model = SystemSettingModel

    def get_by_key(self, key: str) -> SystemSettingDTO:
        return self._get(key, SystemSettingDTO)

    def get_values(self, session: Session, keys: Sequence[str]) -> dict[str, JsonValue]:
        statement = select(SystemSettingModel.key, SystemSettingModel.value).where(SystemSettingModel.key.in_(keys))
        return {key: value for key, value in session.execute(statement)}

    def add_defaults(self, connection: Connection, defaults: Mapping[str, JsonValue]) -> None:
        statement = insert(SystemSettingModel).values([{'key': key, 'value': value} for key, value in defaults.items()])
        connection.execute(statement.on_conflict_do_nothing(index_elements=[SystemSettingModel.key]))

    def set_value(self, key: str, value: JsonValue) -> SystemSettingDTO:
        statement = insert(SystemSettingModel).values(key=key, value=value)
        statement = statement.on_conflict_do_update(
            index_elements=[SystemSettingModel.key],
            set_={'value': statement.excluded.value, 'updated_at': func.now()},
        ).returning(SystemSettingModel)

        with self._write_session() as session:
            return SystemSettingDTO.model_validate(session.scalars(statement).one())
