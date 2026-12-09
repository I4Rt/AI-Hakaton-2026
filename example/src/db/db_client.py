from sqlalchemy import create_engine, Engine
from sqlalchemy.orm import scoped_session, sessionmaker
from contextlib import contextmanager
from sqlalchemy import text
from loguru import logger

class DBEngineHolder:
    
    def __init__(
        self, 
        host:str, 
        port:int, 
        db_name:str, 
        user:str, 
        password:str
    ):
        try:
            # logger.info(f"[ CONNECTING ]: postgresql://{user}:{password}@{host}:{port}/{db_name}")
            self.__engine = create_engine(
                f"postgresql://{user}:{password}@{host}:{port}/{db_name}", 
                echo=False
            )
            with self.__engine.connect() as connection:
                logger.info("Успешное подключение к базе данных!")
        except Exception as e:
            logger.error(f'Ошибка подключения к базе данных: {e}')
            raise e
        
    def get_engine(
        self
    ) -> Engine:
        return self.__engine

class DBSessionMaker:
    def __init__(
        self, 
        engine:Engine
    ):
        self.__engine = engine
        
    @contextmanager
    def get_session(
        self
    ):
        """Сессия-транзакция: commit при успешном выходе, rollback при исключении.

        Это даёт репозиториям атомарность «в рамках одной транзакции» —
        например, для удаления Markup вместе с S3FileModel.
        """
        db_session = scoped_session(
            sessionmaker(
                autocommit=False, 
                autoflush=True, 
                bind=self.__engine
            )
        )
        try:
            yield db_session
            db_session.commit()
        except Exception:
            db_session.rollback()
            raise
        finally:
            db_session.close()
