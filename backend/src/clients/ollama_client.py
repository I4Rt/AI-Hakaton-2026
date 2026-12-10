"""Синхронный клиент Ollama.

Клиент держит `ollama.Client` и умеет только протокол чата: массив сообщений,
обычный текст и JSON Schema в `format`. Промптов, форм и истории диалога здесь нет.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import httpx
import ollama
from loguru import logger
from ollama import Client, RequestError, ResponseError

from .client_protocol import ClientProtocol


_THINK_BLOCK = re.compile(r'<think>.*?</think>', re.DOTALL | re.IGNORECASE)
_THINK_TAG = re.compile(r'</?think>', re.IGNORECASE)
_ROLES = frozenset({'system', 'user', 'assistant'})
_THINKING_MODEL_MARKERS = (
    'qwen3',
    't-lite',
    'gigachat',
    'deepseek-r1',
    'gpt-oss',
)
_CONNECTION_ERRORS = (
    ConnectionError,
    TimeoutError,
    OSError,
    httpx.TransportError,
)


@dataclass(frozen=True)
class OllamaChatResult:
    """Один ответ модели. Клиент его не запоминает."""

    content: str
    prompt_tokens: int
    output_tokens: int
    tokens_per_second: float | None
    eval_duration_ns: int
    prompt_eval_duration_ns: int
    load_duration_ns: int
    total_duration_ns: int


def model_supports_think(model_name: str) -> bool:
    lowered = model_name.lower()
    return any(marker in lowered for marker in _THINKING_MODEL_MARKERS)


def capabilities_support_think(capabilities: list) -> bool:
    names = {item.lower() for item in capabilities if isinstance(item, str)}
    return 'thinking' in names or 'think' in names


def visible_answer(content: str) -> str:
    """Убирает блок размышления, если модель вставила его в текст ответа."""
    text = _THINK_BLOCK.sub('', content)
    return _THINK_TAG.sub('', text).strip()


class OllamaClient(ClientProtocol):
    """Подключение к Ollama, параметры генерации и один запрос чата."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        timeout_seconds: float,
        probe_timeout_seconds: float,
        temperature: float,
        num_ctx: int,
        num_predict: int,
        keep_alive: str,
        think: bool,
        max_concurrent: int,
    ):
        self.base_url = base_url.strip().rstrip('/')
        self.api_key = api_key.strip()
        self.model = model.strip()
        self.timeout_seconds = timeout_seconds
        self.probe_timeout_seconds = probe_timeout_seconds
        self.think = think
        self._options = {
            'temperature': temperature,
            'num_ctx': num_ctx,
            'num_predict': num_predict,
        }
        self._keep_alive = keep_alive
        self._supports_think = model_supports_think(self.model)
        self._slots = threading.BoundedSemaphore(max(1, max_concurrent))
        self._client = self._build_client()
        self.initialized = False

    def _headers(self) -> dict[str, str]:
        if not self.api_key:
            return {}
        return {'Authorization': f'Bearer {self.api_key}'}

    def _build_client(self) -> Client:
        kwargs: dict = {
            'host': self.base_url,
            'trust_env': False,
            'timeout': httpx.Timeout(self.timeout_seconds),
        }
        headers = self._headers()
        if headers:
            kwargs['headers'] = headers
        return ollama.Client(**kwargs)

    def on_startup_initialization(self) -> None:
        """Проверяет, что Ollama отвечает, и узнаёт, можно ли передать `think`."""
        if not self.base_url:
            raise self.ClientUnmatchedException('OllamaClient: base url is empty')
        if not self.model:
            raise self.ClientUnmatchedException('OllamaClient: model name is empty')
        self._probe()
        self._supports_think = self._detect_think_support()
        self.initialized = True
        logger.info(
            f'OllamaClient: ready, model {self.model}, think_supported={self._supports_think}'
        )

    def chat(
        self,
        messages: Sequence[Mapping[str, str]],
        response_format: dict | None = None,
    ) -> OllamaChatResult:
        """Один запрос `/api/chat` без стрима.

        `response_format` — JSON Schema для поля `format`. Без неё ответ текстовый.
        """
        if not self.initialized:
            raise self.ClientNotInitializedException('OllamaClient: client is not initialized')
        payload = self._messages(messages)
        if response_format is not None and not isinstance(response_format, dict):
            raise self.ClientUnmatchedException(
                'OllamaClient: response format must be a JSON schema object'
            )

        kwargs: dict = {
            'model': self.model,
            'messages': payload,
            'stream': False,
            'options': self._options,
            'keep_alive': self._keep_alive,
        }
        if response_format is not None:
            kwargs['format'] = response_format
        if self._supports_think:
            kwargs['think'] = self.think

        self._slots.acquire()
        try:
            response = self._client.chat(**kwargs)
        except ResponseError as error:
            logger.error(
                f'OllamaClient.chat: model {self.model} API error {error.status_code}: {error.error}'
            )
            raise self.BadClientResponceException(
                f'OllamaClient: model {self.model} API error {error.status_code}'
            ) from error
        except RequestError as error:
            logger.error(f'OllamaClient.chat: model {self.model} request error: {error.error}')
            raise self.BadClientResponceException(
                f'OllamaClient: model {self.model} request error'
            ) from error
        except _CONNECTION_ERRORS as error:
            logger.error(f'OllamaClient.chat: model {self.model} is unreachable: {error}')
            raise self.ClientUnreachableException(
                f'OllamaClient: model {self.model} is unreachable'
            ) from error
        finally:
            self._slots.release()

        return self._result(response)

    def _messages(self, messages: Sequence[Mapping[str, str]]) -> list[dict[str, str]]:
        if not messages:
            raise self.ClientUnmatchedException('OllamaClient: messages are empty')
        prepared: list[dict[str, str]] = []
        for message in messages:
            role = message.get('role')
            content = message.get('content')
            if role not in _ROLES or not isinstance(content, str):
                raise self.ClientUnmatchedException('OllamaClient: invalid message')
            prepared.append({'role': role, 'content': content})
        return prepared

    def _result(self, response: object) -> OllamaChatResult:
        message = getattr(response, 'message', None)
        content = getattr(message, 'content', None) if message is not None else None
        if not isinstance(content, str):
            logger.error(f'OllamaClient.chat: model {self.model} returned no assistant content')
            raise self.BadClientResponceException(
                f'OllamaClient: model {self.model} returned no assistant content'
            )
        prompt_tokens = int(getattr(response, 'prompt_eval_count', 0) or 0)
        output_tokens = int(getattr(response, 'eval_count', 0) or 0)
        eval_duration_ns = int(getattr(response, 'eval_duration', 0) or 0)
        prompt_eval_duration_ns = int(getattr(response, 'prompt_eval_duration', 0) or 0)
        load_duration_ns = int(getattr(response, 'load_duration', 0) or 0)
        total_duration_ns = int(getattr(response, 'total_duration', 0) or 0)
        speed = None
        if output_tokens and eval_duration_ns > 0:
            speed = output_tokens / (eval_duration_ns / 1_000_000_000)
        return OllamaChatResult(
            content=visible_answer(content),
            prompt_tokens=prompt_tokens,
            output_tokens=output_tokens,
            tokens_per_second=speed,
            eval_duration_ns=eval_duration_ns,
            prompt_eval_duration_ns=prompt_eval_duration_ns,
            load_duration_ns=load_duration_ns,
            total_duration_ns=total_duration_ns,
        )

    def _probe(self) -> None:
        base = self.base_url.rstrip('/')
        try:
            with httpx.Client(
                trust_env=False,
                timeout=self.probe_timeout_seconds,
                headers=self._headers(),
            ) as http:
                version_response = http.get(f'{base}/api/version')
                version_response.raise_for_status()
                tags_response = http.get(f'{base}/api/tags')
                tags_response.raise_for_status()
                version_payload = version_response.json()
                tags_payload = tags_response.json()
        except Exception as error:
            raise self.ClientUnreachableException(
                f'OllamaClient: init exception - client not available ({error})'
            ) from error
        if not isinstance(version_payload, dict) or not isinstance(tags_payload, dict):
            raise self.ClientUnreachableException(
                'OllamaClient: init exception - unexpected probe payload'
            )

    def _detect_think_support(self) -> bool:
        """Смотрит capabilities модели. При сбое проверки остаётся эвристика по имени."""
        base = self.base_url.rstrip('/')
        try:
            with httpx.Client(
                trust_env=False,
                timeout=max(self.probe_timeout_seconds, 15.0),
                headers=self._headers(),
            ) as http:
                response = http.post(f'{base}/api/show', json={'name': self.model})
                response.raise_for_status()
                payload = response.json()
        except Exception:
            return model_supports_think(self.model)
        capabilities = payload.get('capabilities') if isinstance(payload, dict) else None
        if not isinstance(capabilities, list):
            return model_supports_think(self.model)
        return capabilities_support_think(capabilities)
