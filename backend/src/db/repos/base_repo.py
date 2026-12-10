from contextlib import contextmanager
from typing import TypeVar

from pydantic import BaseModel as DTO
from sqlalchemy import Connection, delete, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateColumn
from sqlalchemy.sql.sqltypes import Enum as EnumType
from loguru import logger

from .repo_protocol import RepoProtocol
from src.db.db_client import DBEngineHolder, DBSessionMaker
from src.db.models.base_model import BaseModel

ResultDTO = TypeVar('ResultDTO', bound=DTO)

class BaseRepo(RepoProtocol):
    """Общая часть репозиториев: хранение ссылок на БД и создание своей таблицы.

    Конкретный репозиторий задаёт `_model` и добавляет методы доступа к данным.
    """

    _model: type[BaseModel]

    def __init__(
        self,
        db_ses_maker:     DBSessionMaker,
        db_engine_holder: DBEngineHolder
    ):
        self._db_ses_maker     = db_ses_maker
        self._db_engine_holder = db_engine_holder

    def create_table(self, connection: Connection | None = None) -> None:
        """Создаёт таблицу, если её нет, и добавляет недостающие колонки модели.

        `Table.create(checkfirst=True)` не меняет уже существующую таблицу,
        поэтому новые поля модели иначе появляются только ручным ALTER.
        Типы, переименования и удаления
        колонок по-прежнему не трогаем — для этого нужен Alembic.
        """
        if connection is None:
            with self._db_engine_holder.get_engine().begin() as connection:
                self.create_table(connection)
            return

        table  = self._model.__table__
        try:
            table.create(connection, checkfirst=True)
            self.__add_missing_columns(connection, table)
        except Exception as e:
            raise self.RepoException(
                f'Table "{table.name}" creation failed'
            ) from e

    def __add_missing_columns(self, connection, table) -> None:
        inspector = inspect(connection)
        existing = {column['name'] for column in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in existing:
                continue
            if isinstance(column.type, EnumType):
                column.type.create(connection, checkfirst=True)
            column_ddl = str(CreateColumn(column).compile(dialect=connection.dialect))
            connection.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN {column_ddl}'))
            logger.info(f'Added column "{table.name}.{column.name}"')

    @contextmanager
    def _write_session(self):
        try:
            with self._db_ses_maker.get_session() as session:
                yield session
        except IntegrityError as exc:
            code = getattr(exc.orig, 'pgcode', None)
            if code == '23505':
                raise self.EntityAlreadyExistsException('A record with this identifier already exists') from exc
            if code == '23503':
                raise self.EntityNotFoundException('The referenced record does not exist') from exc
            raise

    def _insert(self, data: DTO, result_type: type[ResultDTO]) -> ResultDTO:
        with self._write_session() as session:
            return self._insert_in_session(session, data, result_type)

    def _insert_in_session(self, session: Session, data: DTO, result_type: type[ResultDTO]) -> ResultDTO:
        entity = self._model(**data.model_dump())
        session.add(entity)
        session.flush()
        return result_type.model_validate(entity)

    def _get(self, key: object, result_type: type[ResultDTO]) -> ResultDTO:
        with self._db_ses_maker.get_session() as session:
            entity = session.get(self._model, key)
            if entity is None:
                raise self.EntityNotFoundException(f'{self._model.__tablename__}: {key} does not exist')
            return result_type.model_validate(entity)

    def _delete(self, session: Session, key: object) -> None:
        statement = delete(self._model).where(self._model.id == key).returning(self._model.id)
        if session.scalar(statement) is None:
            raise self.EntityNotFoundException(f'{self._model.__tablename__}: {key} does not exist')
