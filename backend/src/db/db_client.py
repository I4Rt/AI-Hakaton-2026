from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import URL, Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker


class DBEngineHolder:
    def __init__(
        self,
        host: str,
        port: int,
        db_name: str,
        user: str,
        password: str,
    ) -> None:
        url = URL.create(
            'postgresql+psycopg2',
            username=user,
            password=password,
            host=host,
            port=port,
            database=db_name,
        )
        self.__engine = create_engine(
            url,
            pool_pre_ping=True,
            hide_parameters=True,
            connect_args={'connect_timeout': 5},
        )

    def get_engine(self) -> Engine:
        return self.__engine


class DBSessionMaker:
    def __init__(self, engine: Engine) -> None:
        self.__session_factory = sessionmaker(bind=engine)

    @contextmanager
    def get_session(self, *, isolation_level: str | None = None) -> Iterator[Session]:
        """Сессия-транзакция: commit при успешном выходе, rollback при исключении.

        Это даёт репозиториям атомарность «в рамках одной транзакции».
        """
        with self.__session_factory.begin() as db_session:
            if isolation_level is not None:
                db_session.connection(execution_options={'isolation_level': isolation_level})
            yield db_session
