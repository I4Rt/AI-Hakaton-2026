from .client_protocol import ClientProtocol


from typing import TypeVar, Type
from pydantic import BaseModel, TypeAdapter
from loguru import logger
from redis import Redis


T = TypeVar('T', bound=BaseModel)

class RedisClient(ClientProtocol):

    __DAFAULT_LIFETIME = 60*60*2
    
    def __init__(
        self,
        redis_client: Redis,
    ):
        self.__redis_client = redis_client
        
    def on_startup_initialization(self):
        result = self.__redis_client.ping()
        if not result:
            raise self.ClientUnreachableException(
                f'RedisService: Init exception - client not avaliable'
            )

    def register_processed(self, key: str, ttl_seconds: int) -> bool:
        """Регистрирует ключ обработанного сообщения (защита от дублей).

        Атомарно `SET key 1 NX EX ttl`:
        - True  — ключ записан впервые (сообщение новое, обрабатываем);
        - False — ключ уже был (дубль, пропускаем).

        При недоступности Redis возвращаем True (не теряем сообщение —
        at-least-once ценой возможного повтора), инцидент пишем в лог.
        """
        try:
            created = self.__redis_client.set(
                name = str(key),
                value = '1',
                nx    = True,
                ex    = ttl_seconds,
            )
        except Exception as e:
            logger.warning(f'RedisClient.register_processed: Exception {e} {str(e)}')
            return True
        return bool(created)

    def set_expiring(self, key: str, value: str, ttl_seconds: int) -> bool:
        """Пишет строку с TTL. False — Redis недоступен."""
        try:
            self.__redis_client.set(
                name  = str(key),
                value = value,
                ex    = ttl_seconds,
            )
        except Exception as e:
            logger.warning(f'RedisClient.set_expiring: Exception {e} {str(e)}')
            return False
        return True

    def take(self, key: str) -> str | None:
        """Атомарно забирает и удаляет значение (GETDEL).

        None — ключа нет или Redis недоступен. Повторный вызов с тем же ключом
        ничего не вернёт.
        """
        try:
            data = self.__redis_client.getdel(str(key))
        except Exception as e:
            logger.warning(f'RedisClient.take: Exception {e} {str(e)}')
            return None
        if data is None:
            return None
        if isinstance(data, bytes):
            return data.decode('utf-8')
        return str(data)

    def __set_value(
        self,
        key: str|tuple,
        value: T,
        lifetime:int=__DAFAULT_LIFETIME
    ) -> bool:
        try:
            self.__redis_client.setex(
                name  = str(key), 
                time  = lifetime, 
                value = value.model_dump_json()
            )
        except Exception as e:
            logger.warning(f'RedisService.__set_value: Exception {e} {str(e)}')
            return False
        return True

    def get(
        self,
        key: str
    ):
        try:
            # print('getting', key)
            return self.__redis_client.get(
                str(key)
            )
        except Exception as e:
            logger.warning(f'RedisService.get_value: Exception {e} {str(e)}')
            return 

    def remove(
        self,
        key: str
    ):
        self.__redis_client.delete(
            str(key)
        )    
    
    def __get(
        self,
        key: str|tuple,
        object_type: Type[T],
        refresh_time:int=0
    ) -> T|None:
        try:
            # print('getting', key)
            data = self.__redis_client.get(
                str(key)
            )
        except Exception as e:
            logger.warning(f'RedisService.get_value: Exception {e} {str(e)}')
            return 
        if data:
            if refresh_time > 0:
                self.__redis_client.expire(str(key), refresh_time)
            try:
                # print('getting:', str(key), data)
                adapter=TypeAdapter(object_type)
                dto = adapter.validate_json(data)
                return dto
            except Exception as e:
                raise self.ModelLoadingException(str(e))
        return
            