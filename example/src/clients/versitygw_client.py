"""Низкоуровневый клиент VersityGW (S3 + POSIX).

VersityGW — это S3-шлюз поверх обычной POSIX-файловой системы. Один и тот же
файл доступен двумя путями:

    - по S3-протоколу (HTTP/HTTPS) — как у любого S3-совместимого хранилища;
    - напрямую с диска — POSIX-бэкенд раскладывает объекты по дереву каталогов:

          top level: {posix_root}
          bucket:    mybucket          -> {posix_root}/mybucket
          object:    a/b/c/myobject    -> {posix_root}/mybucket/a/b/c/myobject

Это и есть мотивация перехода с «облачного» S3 (Yandex) на VersityGW: бэкенд
загружает датасеты/веса как S3-объекты, а сервис обучения читает их как обычные
файлы на диске (без сети), и наоборот — отдаёт результат, доступный по HTTPS.

Клиент даёт ТОЛЬКО низкоуровневые операции над S3-объектами и POSIX-файлами
(загрузка, скачивание, удаление, листинг, получение ссылок). Бизнес-логика
(data_service) строится поверх этого клиента отдельно.

S3-операции выполняются через boto3 c path-style адресацией и SigV4 — VersityGW
ожидает именно такой режим.
"""
from __future__ import annotations

import os
from pathlib import Path, PurePosixPath
from typing import BinaryIO
from urllib.parse import unquote, urlparse

import boto3
from botocore.client import Config
from botocore.exceptions import BotoCoreError, ClientError, EndpointConnectionError
from loguru import logger

from .client_protocol import ClientProtocol
from src.dto.s3_file_dto import S3FileLinksDTO, S3ObjectDTO


class VersityGWClient(ClientProtocol):
    """S3-клиент VersityGW с доступом к тем же объектам как к POSIX-файлам."""

    class BucketAlreadyExistsException(Exception):
        pass

    class BucketNotFoundException(Exception):
        pass

    class ObjectNotFoundException(Exception):
        pass

    class UploadException(Exception):
        pass

    class DownloadException(Exception):
        pass

    __PRESIGN_DEFAULT_TTL_SEC = 3600

    def __init__(
        self,
        endpoint_url: str,
        access_key: str,
        secret_key: str,
        posix_root: str,
        region: str = "us-east-1",
        public_endpoint_url: str | None = None,
        default_bucket: str | None = None,
    ):
        """
        endpoint_url        — внутренний адрес S3 API VersityGW (для операций).
        access_key/secret   — учётные данные root-пользователя шлюза.
        posix_root          — корень POSIX-бэкенда, видимый с узла обучения.
        region              — регион подписи (совпадает с настройкой шлюза).
        public_endpoint_url — внешний (HTTPS) адрес для presigned-ссылок наружу;
                              если не задан — presign считается от `endpoint_url`.
        default_bucket      — бакет по умолчанию (для удобства вызывающего кода).
        """
        self.__endpoint_url        = endpoint_url.rstrip("/")
        self.__public_endpoint_url = (public_endpoint_url or endpoint_url).rstrip("/")
        self.__access_key          = access_key
        self.__secret_key          = secret_key
        self.__region              = region
        self.__posix_root          = PurePosixPath(posix_root)
        self.default_bucket        = default_bucket

        # Основной клиент (операции) и отдельный клиент для presigned-ссылок,
        # подписанных под внешний HTTPS-хост. Создаются в on_startup_initialization.
        self.__s3 = None
        self.__s3_public = None

    # ------------------------------------------------------------------ #
    # Инициализация                                                       #
    # ------------------------------------------------------------------ #

    def on_startup_initialization(self) -> None:
        """Создаёт S3-клиентов и проверяет доступность шлюза (list_buckets)."""
        cfg = Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            retries={"max_attempts": 3, "mode": "standard"},
        )
        self.__s3 = boto3.client(
            "s3",
            endpoint_url=self.__endpoint_url,
            aws_access_key_id=self.__access_key,
            aws_secret_access_key=self.__secret_key,
            region_name=self.__region,
            config=cfg,
        )
        # Отдельный клиент под внешний хост нужен только если он отличается:
        # подпись presigned-URL привязана к хосту запроса.
        if self.__public_endpoint_url != self.__endpoint_url:
            self.__s3_public = boto3.client(
                "s3",
                endpoint_url=self.__public_endpoint_url,
                aws_access_key_id=self.__access_key,
                aws_secret_access_key=self.__secret_key,
                region_name=self.__region,
                config=cfg,
            )
        else:
            self.__s3_public = self.__s3

        try:
            self.__s3.list_buckets()
        except (EndpointConnectionError, BotoCoreError, ClientError) as e:
            raise self.ClientUnreachableException(
                f"VersityGWClient: gateway unreachable at {self.__endpoint_url} ({e})"
            ) from e

        logger.info(
            f"VersityGW client is ready "
            f"(endpoint={self.__endpoint_url}, posix_root={self.__posix_root})."
        )

    # ------------------------------------------------------------------ #
    # Бакеты                                                              #
    # ------------------------------------------------------------------ #

    def list_buckets(self) -> list[str]:
        resp = self.__client().list_buckets()
        return [b["Name"] for b in resp.get("Buckets", [])]

    def bucket_exists(self, bucket: str) -> bool:
        try:
            self.__client().head_bucket(Bucket=bucket)
            return True
        except ClientError as e:
            if self.__error_code(e) in ("404", "NoSuchBucket", "NotFound"):
                return False
            raise

    def create_bucket(self, bucket: str) -> None:
        try:
            self.__client().create_bucket(Bucket=bucket)
            logger.info(f"VersityGW: bucket '{bucket}' created.")
        except ClientError as e:
            if self.__error_code(e) in ("BucketAlreadyExists", "BucketAlreadyOwnedByYou"):
                raise self.BucketAlreadyExistsException(
                    f"Bucket '{bucket}' already exists"
                ) from e
            raise

    def ensure_bucket(self, bucket: str) -> None:
        """Идемпотентно гарантирует существование бакета."""
        try:
            self.create_bucket(bucket)
        except self.BucketAlreadyExistsException:
            pass

    # ------------------------------------------------------------------ #
    # Загрузка объектов (S3 put)                                          #
    # ------------------------------------------------------------------ #

    def upload_file(
        self,
        bucket: str,
        key: str,
        file_path: str | os.PathLike,
        content_type: str | None = None,
    ) -> S3ObjectDTO:
        """Загружает локальный файл как S3-объект; возвращает его метаданные."""
        extra = {"ContentType": content_type} if content_type else None
        try:
            self.__client().upload_file(
                Filename=str(file_path),
                Bucket=bucket,
                Key=key,
                ExtraArgs=extra,
            )
        except (BotoCoreError, ClientError) as e:
            raise self.UploadException(
                f"Upload failed for s3://{bucket}/{key}: {e}"
            ) from e
        return self.stat_object(bucket, key)

    def upload_fileobj(
        self,
        bucket: str,
        key: str,
        fileobj: BinaryIO,
        content_type: str | None = None,
    ) -> S3ObjectDTO:
        """Загружает объект из файлоподобного потока (стрим)."""
        extra = {"ContentType": content_type} if content_type else None
        try:
            self.__client().upload_fileobj(
                Fileobj=fileobj,
                Bucket=bucket,
                Key=key,
                ExtraArgs=extra,
            )
        except (BotoCoreError, ClientError) as e:
            raise self.UploadException(
                f"Upload (stream) failed for s3://{bucket}/{key}: {e}"
            ) from e
        return self.stat_object(bucket, key)

    def upload_bytes(
        self,
        bucket: str,
        key: str,
        data: bytes,
        content_type: str | None = None,
    ) -> S3ObjectDTO:
        """Загружает объект из байтов в памяти."""
        kwargs = {"Bucket": bucket, "Key": key, "Body": data}
        if content_type:
            kwargs["ContentType"] = content_type
        try:
            self.__client().put_object(**kwargs)
        except (BotoCoreError, ClientError) as e:
            raise self.UploadException(
                f"Upload (bytes) failed for s3://{bucket}/{key}: {e}"
            ) from e
        return self.stat_object(bucket, key)

    # ------------------------------------------------------------------ #
    # Скачивание объектов (S3 get)                                        #
    # ------------------------------------------------------------------ #

    def download_file(
        self,
        bucket: str,
        key: str,
        dest_path: str | os.PathLike,
    ) -> str:
        """Скачивает S3-объект в локальный файл; возвращает путь назначения."""
        dest = Path(dest_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.__client().download_file(
                Bucket=bucket,
                Key=key,
                Filename=str(dest),
            )
        except ClientError as e:
            if self.__error_code(e) in ("404", "NoSuchKey", "NotFound"):
                raise self.ObjectNotFoundException(
                    f"Object s3://{bucket}/{key} not found"
                ) from e
            raise self.DownloadException(
                f"Download failed for s3://{bucket}/{key}: {e}"
            ) from e
        except BotoCoreError as e:
            raise self.DownloadException(
                f"Download failed for s3://{bucket}/{key}: {e}"
            ) from e
        return str(dest)

    def download_bytes(self, bucket: str, key: str) -> bytes:
        """Читает тело S3-объекта целиком в память."""
        try:
            resp = self.__client().get_object(Bucket=bucket, Key=key)
            return resp["Body"].read()
        except ClientError as e:
            if self.__error_code(e) in ("404", "NoSuchKey", "NotFound"):
                raise self.ObjectNotFoundException(
                    f"Object s3://{bucket}/{key} not found"
                ) from e
            raise self.DownloadException(
                f"Download (bytes) failed for s3://{bucket}/{key}: {e}"
            ) from e

    # ------------------------------------------------------------------ #
    # Удаление, проверка, листинг, метаданные                             #
    # ------------------------------------------------------------------ #

    def delete_object(self, bucket: str, key: str) -> None:
        self.__client().delete_object(Bucket=bucket, Key=key)

    def delete_prefix(self, bucket: str, prefix: str) -> int:
        """Удаляет все объекты под префиксом (каталог на POSIX-бэкенде); возвращает их число.

        Пустой префикс запрещён — это удалило бы весь бакет.
        """
        if not prefix.strip("/"):
            raise ValueError("Refusing to delete objects with an empty prefix")
        keys = [obj.key for obj in self.list_objects(bucket, prefix)]
        # DeleteObjects принимает не больше 1000 ключей за запрос.
        for start in range(0, len(keys), 1000):
            self.__client().delete_objects(
                Bucket=bucket,
                Delete={
                    "Objects": [{"Key": key} for key in keys[start:start + 1000]],
                    "Quiet": True,
                },
            )
        return len(keys)

    def object_exists(self, bucket: str, key: str) -> bool:
        try:
            self.__client().head_object(Bucket=bucket, Key=key)
            return True
        except ClientError as e:
            if self.__error_code(e) in ("404", "NoSuchKey", "NotFound"):
                return False
            raise

    def stat_object(self, bucket: str, key: str) -> S3ObjectDTO:
        """Возвращает метаданные объекта (без тела)."""
        try:
            head = self.__client().head_object(Bucket=bucket, Key=key)
        except ClientError as e:
            if self.__error_code(e) in ("404", "NoSuchKey", "NotFound"):
                raise self.ObjectNotFoundException(
                    f"Object s3://{bucket}/{key} not found"
                ) from e
            raise
        etag = head.get("ETag")
        return S3ObjectDTO(
            bucket=bucket,
            key=key,
            size=head.get("ContentLength"),
            etag=etag.strip('"') if isinstance(etag, str) else etag,
            content_type=head.get("ContentType"),
            last_modified=head.get("LastModified"),
            posix_path=str(self.get_posix_path(bucket, key)),
        )

    def list_objects(self, bucket: str, prefix: str = "") -> list[S3ObjectDTO]:
        """Перечисляет объекты бакета по префиксу (с пагинацией)."""
        paginator = self.__client().get_paginator("list_objects_v2")
        items: list[S3ObjectDTO] = []
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                key = obj["Key"]
                etag = obj.get("ETag")
                items.append(
                    S3ObjectDTO(
                        bucket=bucket,
                        key=key,
                        size=obj.get("Size"),
                        etag=etag.strip('"') if isinstance(etag, str) else etag,
                        content_type=None,
                        last_modified=obj.get("LastModified"),
                        posix_path=str(self.get_posix_path(bucket, key)),
                    )
                )
        return items

    # ------------------------------------------------------------------ #
    # Ссылки: локальная (POSIX) и удалённая (HTTPS)                        #
    # ------------------------------------------------------------------ #

    def get_posix_path(self, bucket: str, key: str) -> PurePosixPath:
        return self.__posix_root / bucket / key

    def get_https_url(
        self,
        bucket: str,
        key: str,
        expires_in: int = __PRESIGN_DEFAULT_TTL_SEC,
    ) -> str:
        """Предподписанная (presigned) HTTPS-ссылка на скачивание объекта.

        Ссылка подписывается под внешним хостом (`public_endpoint_url`), поэтому
        годится для выдачи наружу (например, как `s3_link` в БД оркестратора).
        """
        return self.__public_client().generate_presigned_url(
            ClientMethod="get_object",
            Params={"Bucket": bucket, "Key": key},
            ExpiresIn=expires_in,
        )

    def get_presigned_put_url(
        self,
        bucket: str,
        key: str,
        expires_in: int = __PRESIGN_DEFAULT_TTL_SEC,
    ) -> str:
        """Предподписанная HTTPS-ссылка на загрузку объекта (PUT)."""
        return self.__public_client().generate_presigned_url(
            ClientMethod="put_object",
            Params={"Bucket": bucket, "Key": key},
            ExpiresIn=expires_in,
        )

    def get_public_url(self, bucket: str, key: str) -> str:
        """Прямая (не подписанная) HTTPS-ссылка на объект (path-style)."""
        return f"{self.__public_endpoint_url}/{bucket}/{key}"

    def get_file_links(
        self,
        bucket: str,
        key: str,
        expires_in: int = __PRESIGN_DEFAULT_TTL_SEC,
    ) -> S3FileLinksDTO:
        """Пара ссылок на один объект: локальная (POSIX) + удалённая (HTTPS)."""
        return S3FileLinksDTO(
            bucket=bucket,
            key=key,
            posix_path=str(self.get_posix_path(bucket, key)),
            https_url=self.get_https_url(bucket, key, expires_in=expires_in),
        )

    def resolve_object(
        self,
        posix_path: str | None = None,
        url: str | None = None,
    ) -> tuple[str, str] | None:
        """Восстанавливает `(bucket, key)` объекта по POSIX-пути или path-style ссылке.

        POSIX-путь разбирается относительно `posix_root` этого узла; если путь
        вне корня (другая точка монтирования), используется ссылка
        `{endpoint}/{bucket}/{key}[?подпись]`. None — координаты не определены.
        """
        if posix_path:
            try:
                relative = Path(posix_path).expanduser().resolve().relative_to(self.__posix_root)
            except ValueError:
                relative = None
            if relative is not None and len(relative.parts) >= 2:
                return relative.parts[0], PurePosixPath(*relative.parts[1:]).as_posix()

        if url:
            path = unquote(urlparse(url).path)
            for endpoint in (self.__public_endpoint_url, self.__endpoint_url):
                prefix = urlparse(endpoint).path.rstrip("/")
                if prefix and path.startswith(prefix + "/"):
                    path = path[len(prefix):]
                    break
            bucket, _, key = path.lstrip("/").partition("/")
            if bucket and key:
                return bucket, key

        return None

    # ------------------------------------------------------------------ #
    # Служебное                                                           #
    # ------------------------------------------------------------------ #

    def __client(self):
        if self.__s3 is None:
            raise self.ClientUnreachableException(
                "VersityGWClient is not initialized (call on_startup_initialization)"
            )
        return self.__s3

    def __public_client(self):
        if self.__s3_public is None:
            raise self.ClientUnreachableException(
                "VersityGWClient is not initialized (call on_startup_initialization)"
            )
        return self.__s3_public

    @staticmethod
    def __error_code(e: ClientError) -> str:
        return str(e.response.get("Error", {}).get("Code", ""))
