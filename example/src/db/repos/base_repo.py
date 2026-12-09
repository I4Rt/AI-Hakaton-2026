from .repo_protocol import RepoProtocol
from src.db.db_client import DBEngineHolder, DBSessionMaker
from src.db.models.base_model import BaseModel

from sqlalchemy import inspect, text
from sqlalchemy.schema import CreateColumn
from sqlalchemy.sql.sqltypes import Enum as EnumType
from loguru import logger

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

    def create_table(self):
        """Создаёт таблицу, если её нет, и добавляет недостающие колонки модели.

        `Table.create(checkfirst=True)` не меняет уже существующую таблицу,
        поэтому новые поля модели (аватар, цвет лейбла и т.п.) иначе
        появляются только ручным ALTER. Типы, переименования и удаления
        колонок по-прежнему не трогаем — для этого нужен Alembic.
        """
        engine = self._db_engine_holder.get_engine()
        table  = self._model.__table__
        try:
            table.create(engine, checkfirst=True)
            self.__add_missing_columns(engine, table)
            logger.info(f'Table "{self._model.__tablename__}" is ready.')
        except Exception as e:
            logger.error(f'creating {self._model.__tablename__} exception: \n{e}')
            raise self.RepoException(
                f'Table "{self._model.__tablename__}" creation failed: {e}'
            )

    def __add_missing_columns(self, engine, table) -> None:
        inspector = inspect(engine)
        if not inspector.has_table(table.name):
            return

        existing = {column['name'] for column in inspector.get_columns(table.name)}
        missing  = [column for column in table.columns if column.name not in existing]
        if not missing:
            return

        dialect = engine.dialect
        with engine.begin() as connection:
            for column in missing:
                if isinstance(column.type, EnumType):
                    column.type.create(connection, checkfirst=True)

                column_ddl = str(CreateColumn(column).compile(dialect=dialect))
                connection.execute(
                    text(f'ALTER TABLE "{table.name}" ADD COLUMN {column_ddl}')
                )
                logger.info(f'Added column "{table.name}.{column.name}"')
