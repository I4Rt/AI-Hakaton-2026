"""Синхронный клиент HTTP API Ollama.

Клиент знает только протокол `/api/chat`: обычный текст и ответ по JSON-схеме.
Системный промпт, схема и текст пользователя приходят снаружи, предметных правил здесь нет.
"""
from __future__ import annotations

import http.client
import json
import re
from urllib import error, request

from loguru import logger

from .client_protocol import ClientProtocol


_THINKING_BLOCK = re.compile(r'<think>.*?</think>', re.DOTALL | re.IGNORECASE)
_THINKING_TAG = re.compile(r'</?think>', re.IGNORECASE)


def visible_answer(content: str) -> str:
    """Убирает размышление и служебную роль, если модель вставила их в текст ответа."""
    text = _THINKING_BLOCK.sub('', content)
    text = _THINKING_TAG.sub('', text)
    lines = [
        line for line in text.splitlines()
        if line.strip().lower() != 'assistant'
    ]
    return '\n'.join(lines).strip()


class _BoundHTTPHandler(request.HTTPHandler):
    """Исходящий HTTP с заданного локального адреса, мимо туннеля VPN."""

    def __init__(self, source_address: str):
        super().__init__()
        self._source_address = (source_address, 0)

    def http_open(self, req):
        source_address = self._source_address

        def connection(host, **kwargs):
            return http.client.HTTPConnection(
                host,
                source_address = source_address,
                **kwargs,
            )

        return self.do_open(connection, req)


def read_json(
    url: str,
    method: str,
    timeout_seconds: int,
    api_key: str,
    body: dict | None = None,
    source_address: str | None = None,
) -> dict:
    """Один HTTP-вызов, который возвращает JSON-объект.

    Ошибки сети и разбор тела остаются сырыми: их переводит вызывающий метод клиента.
    `source_address` выбирает локальный интерфейс, если маршрут по умолчанию ведёт в VPN.
    """
    headers = {'Accept': 'application/json'}
    data = None
    if body is not None:
        data = json.dumps(body).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    if api_key:
        headers['Authorization'] = f'Bearer {api_key}'

    http_request = request.Request(
        url     = url,
        data    = data,
        headers = headers,
        method  = method,
    )
    if source_address:
        opener = request.build_opener(_BoundHTTPHandler(source_address))
        response_cm = opener.open(http_request, timeout = timeout_seconds)
    else:
        response_cm = request.urlopen(http_request, timeout = timeout_seconds)
    with response_cm as response:
        raw = response.read()

    payload = json.loads(raw.decode('utf-8'))
    if not isinstance(payload, dict):
        raise ValueError('Ollama response JSON is not an object')
    return payload


def _matches_schema(value: object, schema: dict) -> bool:
    """Проверяет значение по объявленному в схеме типу, включая элементы массива."""
    json_type = schema.get('type')
    if not isinstance(json_type, str):
        return True
    if json_type == 'string':
        return isinstance(value, str)
    if json_type == 'integer':
        return isinstance(value, int) and not isinstance(value, bool)
    if json_type == 'number':
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if json_type == 'boolean':
        return isinstance(value, bool)
    if json_type == 'object':
        return isinstance(value, dict)
    if json_type == 'array':
        if not isinstance(value, list):
            return False
        items = schema.get('items')
        if not isinstance(items, dict):
            return True
        return all(_matches_schema(item, items) for item in value)
    return True


class OllamaClient(ClientProtocol):
    """Клиент Ollama: креды подключения, имя модели, текст и JSON-схема."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        timeout_seconds: int = 120,
        source_address: str | None = None,
    ):
        self.base_url = base_url.strip().rstrip('/')
        self.api_key = api_key.strip()
        self.model = model.strip()
        self.timeout_seconds = timeout_seconds
        self.source_address = (source_address or '').strip() or None
        self.initialized = False

    def on_startup_initialization(self) -> None:
        """Проверяет, что API Ollama отвечает. Имя модели здесь не подгружается."""
        if not self.base_url:
            raise self.ClientUnmatchedException(
                'OllamaClient: base url is empty'
            )
        if not self.model:
            raise self.ClientUnmatchedException(
                'OllamaClient: model name is empty'
            )
        try:
            read_json(
                url             = f'{self.base_url}/api/tags',
                method          = 'GET',
                timeout_seconds = self.timeout_seconds,
                api_key         = self.api_key,
                source_address  = self.source_address,
            )
        except error.HTTPError as e:
            detail = e.read().decode('utf-8', errors='replace')
            raise self.ClientUnreachableException(
                f'OllamaClient: init exception - HTTP {e.code} ({detail})'
            ) from e
        except (error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError) as e:
            raise self.ClientUnreachableException(
                f'OllamaClient: init exception - client not available ({e})'
            ) from e
        self.initialized = True

    def complete(
        self,
        user_answer: str,
        system_prompt: str,
    ) -> str:
        """Один запрос-ответ.

        system_prompt — требования к полю.
        user_answer — ответ пользователя.
        Возвращает текст сообщения ассистента, без стрима и без истории.
        """
        if not self.initialized:
            raise self.ClientNotInitializedException(
                'OllamaClient: client is not initialized'
            )

        body = {
            'model'   : self.model,
            'stream'  : False,
            'think'   : False,
            'messages': [
                {'role': 'system', 'content': system_prompt},
                {'role': 'user',   'content': user_answer},
            ],
        }
        return self._chat(body, operation='complete')

    def complete_json(
        self,
        user_answer: str,
        json_schema: dict,
        system_prompt: str | None = None,
        temperature: float = 0.1,
    ) -> dict:
        """Один запрос-ответ, где Ollama держит ответ в переданной JSON-схеме.

        json_schema уходит в поле `format` как есть.
        Возвращает разобранный объект. Обязательные поля и объявленные типы
        проверяются здесь: схема на стороне модели не заменяет разбор ответа.
        """
        if not self.initialized:
            raise self.ClientNotInitializedException(
                'OllamaClient: client is not initialized'
            )
        if not isinstance(json_schema, dict) or json_schema.get('type') != 'object':
            raise self.ClientUnmatchedException(
                'OllamaClient: json schema must be an object schema'
            )

        messages: list[dict] = []
        if system_prompt:
            messages.append({'role': 'system', 'content': system_prompt})
        messages.append({'role': 'user', 'content': user_answer})

        body = {
            'model'   : self.model,
            'stream'  : False,
            'think'   : False,
            'messages': messages,
            'format'  : json_schema,
            'options' : {'temperature': temperature},
        }
        content = self._chat(body, operation='complete_json')
        return self._parse_schema_object(content, json_schema)

    def _chat(self, body: dict, operation: str) -> str:
        """POST `/api/chat` без стрима. Возвращает текст сообщения ассистента."""
        try:
            payload = read_json(
                url             = f'{self.base_url}/api/chat',
                method          = 'POST',
                timeout_seconds = self.timeout_seconds,
                api_key         = self.api_key,
                body            = body,
                source_address  = self.source_address,
            )
        except error.HTTPError as e:
            detail = e.read().decode('utf-8', errors='replace')
            logger.error(
                f'OllamaClient.{operation}: HTTP {e.code} for model {self.model}: {detail}'
            )
            raise self.BadClientResponceException(
                f'OllamaClient: HTTP {e.code} for model {self.model}: {detail}'
            ) from e
        except (error.URLError, TimeoutError, OSError) as e:
            logger.error(f'OllamaClient.{operation}: model {self.model} is unreachable: {e}')
            raise self.ClientUnreachableException(
                f'OllamaClient: model {self.model} is unreachable ({e})'
            ) from e
        except (json.JSONDecodeError, ValueError) as e:
            logger.error(f'OllamaClient.{operation}: bad payload for model {self.model}: {e}')
            raise self.BadClientResponceException(
                f'OllamaClient: response is not a JSON object ({e})'
            ) from e

        if payload.get('error'):
            logger.error(
                f'OllamaClient.{operation}: model {self.model} returned error: {payload["error"]}'
            )
            raise self.BadClientResponceException(
                f'OllamaClient: model {self.model} returned error: {payload["error"]}'
            )

        message = payload.get('message')
        content = message.get('content') if isinstance(message, dict) else None
        if not isinstance(content, str):
            logger.error(
                f'OllamaClient.{operation}: model {self.model} returned no assistant content'
            )
            raise self.BadClientResponceException(
                f'OllamaClient: model {self.model} returned no assistant content'
            )
        return visible_answer(content)

    def _parse_schema_object(self, content: str, json_schema: dict) -> dict:
        """Разбирает текст ассистента и сверяет его с обязательными полями схемы."""
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as e:
            logger.error(
                f'OllamaClient.complete_json: model {self.model} content is not JSON: {content!r}'
            )
            raise self.BadClientResponceException(
                f'OllamaClient: model {self.model} content is not JSON ({e})'
            ) from e
        if not isinstance(parsed, dict):
            logger.error(
                f'OllamaClient.complete_json: model {self.model} content is not an object: {content!r}'
            )
            raise self.BadClientResponceException(
                f'OllamaClient: model {self.model} content is not a JSON object'
            )

        required = json_schema.get('required')
        if isinstance(required, list):
            missing = [key for key in required if isinstance(key, str) and key not in parsed]
            if missing:
                logger.error(
                    f'OllamaClient.complete_json: model {self.model} misses {missing}: {parsed!r}'
                )
                raise self.BadClientResponceException(
                    f'OllamaClient: model {self.model} JSON misses required fields: {", ".join(missing)}'
                )

        properties = json_schema.get('properties')
        if isinstance(properties, dict):
            for key, field_schema in properties.items():
                if key not in parsed or not isinstance(field_schema, dict):
                    continue
                if _matches_schema(parsed[key], field_schema):
                    continue
                expected = field_schema.get('type', 'value')
                logger.error(
                    f'OllamaClient.complete_json: model {self.model} field {key} does not match {expected}: {parsed!r}'
                )
                raise self.BadClientResponceException(
                    f'OllamaClient: model {self.model} JSON field {key} does not match {expected}'
                )
        return parsed
