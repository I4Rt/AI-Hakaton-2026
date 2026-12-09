from .base_model import BaseModel
from src.tools.content_type import ContentType

from sqlalchemy import Column, String, DateTime, ForeignKey, func
from sqlalchemy import Enum
from sqlalchemy.dialects.postgresql import UUID
import uuid

class S3FileModel(BaseModel):

    __tablename__  = 's3_file_model'

    id             = Column(UUID(as_uuid=True), primary_key = True, default = uuid.uuid4)

    # owner id: файл занимает дисковую квоту владельца. При шаринге (второй этап)
    # удаление файла владельцем убирает объект и у остальных пользователей.
    user_id        = Column(
        UUID(as_uuid=True),
        ForeignKey('user_model.id', ondelete='CASCADE'),
        nullable = False,
        index    = True
    )

    s3_link        = Column(String(1024), nullable = False)                # HTTPS-ссылка VersityGW (наружу)
    # POSIX-путь к тому же объекту на общем с VersityGW диске: {posix_root}/{bucket}/{key}.
    # server_default нужен, чтобы ADD COLUMN прошёл на непустой таблице.
    s3_posix       = Column(String(1024), nullable = False, server_default = '')
    s3_key         = Column(String(1024), nullable = False, unique = True) # ключ объекта (внутреннее взаимодействие с S3)
    # Бакет VersityGW. NULL — бакет по умолчанию (изображения датасетов);
    # модели лежат в отдельном бакете сервиса обучения.
    s3_bucket      = Column(String(255),  nullable = True)

    # Хранилище универсально: изображения датасетов и обученные модели (.pt).
    content_type   = Column(
        Enum(ContentType, name='content_type', values_callable=lambda e: [i.value for i in e]),
        nullable       = False,
        default        = ContentType.IMAGE,
        server_default = ContentType.IMAGE.value
    )

    created_at     = Column(DateTime(timezone=True), nullable = False, server_default = func.now())

    # объект создается автоматически создается при загрузке файла в датасет
    # Сначала происходит загрузка в s3, если она успешна - создается запись файла
    # сразу после этого создается ссылка на этот объект Markup, разметка по дефолту пустая
    # При мердже датасетов во втором датасете появляется маркап с ссылкой на объект S3FileModel
    # Наличие файла в датасете определяется наличием Markup, если Markup нет - то файла в датасете тоже нет
    # при удалении файла в рамках одной транзакции:
    # 1. проверяется есть ли в markup более одной записи со ссылками на S3FileModel
    # 2. если есть - удаляется только Markup выбранного датасета, если нет - удаляется и MArkup и S3FileModel
