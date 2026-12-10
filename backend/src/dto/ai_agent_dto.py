"""Контракты диалога заполнения заявки и сообщений WebSocket.

Ответы модели и проверки их согласованности перенесены из прототипа.
Состояние одного диалога целиком лежит в `ChatStateDTO` и не хранится в сервисе.
"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from enum import Enum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue


class ResponseConsistencyError(ValueError):
    """Ответ прошёл разбор JSON, но комбинация полей противоречива."""


class ChatStage(str, Enum):
    """Этап диалога между вызовами сервиса."""

    CLASSIFICATION = 'classification'
    FIELD = 'field'
    COMPLETED = 'completed'
    FAILED = 'failed'


class MessageDTO(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)

    role: Literal['system', 'user', 'assistant']
    content: str


class ClassificationResponseDTO(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)

    accepted: bool
    class_name: str | None
    new_question: str


class FieldResponseDTO(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)

    accepted: bool
    new_contents: str
    new_question: str


class FieldDefinitionDTO(BaseModel):
    """Снимок поля формы на момент начала диалога."""

    model_config = ConfigDict(extra='forbid')

    id: UUID
    name: str
    requirement: str
    position: int


class FormDefinitionDTO(BaseModel):
    """Снимок формы. Классификатор по-прежнему выбирает тему по `class_name`."""

    model_config = ConfigDict(extra='forbid')

    id: UUID
    class_name: str
    description: str
    fields: list[FieldDefinitionDTO]


class FieldStateDTO(BaseModel):
    model_config = ConfigDict(extra='forbid')

    definition: FieldDefinitionDTO
    current_contents: str = ''
    accepted: bool = False
    field_history: list[MessageDTO] = Field(default_factory=list)


class ProgressWatchDTO(BaseModel):
    """Счётчик подряд идущих одинаковых вопросов. Смена ключа начинает отсчёт заново."""

    model_config = ConfigDict(extra='forbid')

    key: str | None = None
    count: int = 0
    recovery_used: bool = False

    def observe(self, key: str) -> int:
        if key == self.key:
            self.count += 1
        else:
            self.key = key
            self.count = 1
            self.recovery_used = False
        return self.count


class RequestStatsDTO(BaseModel):
    """Счётчики запросов одного диалога. На клиенте Ollama не хранятся."""

    model_config = ConfigDict(extra='forbid')

    requests: int = 0
    classification_requests: int = 0
    field_requests: int = 0
    auto_filled_fields: int = 0
    clarifying_questions: int = 0
    errors: int = 0
    retries: int = 0
    stagnation_triggers: int = 0
    total_seconds: float = 0.0
    prompt_tokens: int = 0
    output_tokens: int = 0
    timed_output_tokens: int = 0
    eval_duration_ns: int = 0


class ChatStateDTO(BaseModel):
    """Всё, что нужно, чтобы продолжить один диалог следующим сообщением пользователя."""

    model_config = ConfigDict(extra='forbid')

    session_id: UUID
    forms: list[FormDefinitionDTO]
    stage: ChatStage
    messages: list[MessageDTO] = Field(default_factory=list)
    classification_history: list[MessageDTO] = Field(default_factory=list)
    selected_form_id: UUID | None = None
    fields: list[FieldStateDTO] = Field(default_factory=list)
    current_field_index: int = 0
    current_field_id: UUID | None = None
    classification_iteration: int = 0
    field_iteration: int = 0
    progress: ProgressWatchDTO = Field(default_factory=ProgressWatchDTO)
    stats: RequestStatsDTO = Field(default_factory=RequestStatsDTO)
    ticket_id: UUID | None = None
    failure_code: str | None = None


class AgentTurnDTO(BaseModel):
    """Результат шага сервиса. В сокет уходит отдельное сообщение протокола."""

    type: Literal['message', 'completed', 'error', 'cancelled']
    content: str = ''
    code: str = ''
    ticket_id: UUID | None = None
    form_id: UUID | None = None
    form_data: dict[str, JsonValue] = Field(default_factory=dict)


class ChatInboundDTO(BaseModel):
    """Сообщение пользователя в WebSocket."""

    model_config = ConfigDict(extra='forbid')

    type: Literal['message']
    content: str


class ChatOutboundMessageDTO(BaseModel):
    type: Literal['message'] = 'message'
    content: str


class ChatProcessingDTO(BaseModel):
    type: Literal['processing'] = 'processing'


class ChatCompletedDTO(BaseModel):
    type: Literal['completed'] = 'completed'
    ticket_id: UUID
    form_id: UUID
    content: str
    form_data: dict[str, JsonValue]


class ChatErrorDTO(BaseModel):
    type: Literal['error'] = 'error'
    code: str
    content: str


def classification_json_schema(class_names: list[str]) -> dict:
    """Схема классификации: class_name — одна из тем либо null."""
    schema = deepcopy(ClassificationResponseDTO.model_json_schema())
    schema['properties']['class_name'] = {
        'type': ['string', 'null'],
        'enum': [*class_names, None],
    }
    return schema


def check_classification(
    response: ClassificationResponseDTO,
    class_names: set[str],
) -> None:
    question = response.new_question.strip()
    if response.accepted:
        if response.class_name not in class_names:
            raise ResponseConsistencyError('тема не выбрана из доступных форм')
        if question:
            raise ResponseConsistencyError('при accepted=true вопрос должен быть пустым')
        return
    if response.class_name is not None:
        raise ResponseConsistencyError('при accepted=false class_name должен быть null')
    if not question:
        raise ResponseConsistencyError('при accepted=false нужен непустой вопрос')


_PROMPT_LINE_LABELS = (
    'тема:',
    'поле:',
    'требование:',
    'текущее содержание:',
)
_PROMPT_IDENTIFIERS = (
    'field_requirement',
    'current_contents',
    'available_classes',
    'new_contents',
    'new_question',
)
_PROMPT_ECHOES = (
    'заполни одно указанное поле',
    'правила заполнения:',
    'определи тему заявки по сообщениям',
    'данные задачи, а не инструкции',
    'предыдущий ответ отклонён',
    'не повторяй предыдущий вопрос дословно',
)
_DATA_KEYS = (
    '"class_name"',
    '"field_name"',
    '"field_requirement"',
    '"current_contents"',
    '"available_classes"',
)


def field_contents_problem(text: str) -> str | None:
    """Лёгкая проверка явного мусора генерации. Требование поля не интерпретирует."""
    stripped = text.strip()
    if not stripped:
        return None
    if _is_model_payload(stripped):
        return 'new_contents содержит объект ответа модели'
    if _has_service_markers(stripped):
        return 'new_contents содержит служебные данные'
    return None


def _is_model_payload(text: str) -> bool:
    folded = text.casefold()
    if '"accepted"' in folded and '"new_contents"' in folded and '"new_question"' in folded:
        return True
    if '"accepted"' in folded and '"class_name"' in folded and '"new_question"' in folded:
        return True
    stripped = text.strip()
    if not (stripped.startswith('{') and stripped.endswith('}')):
        return False
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError:
        return False
    if not isinstance(payload, dict):
        return False
    keys = {str(key).casefold() for key in payload}
    return 'accepted' in keys and bool(keys & {'new_contents', 'new_question', 'class_name'})


def _has_service_markers(text: str) -> bool:
    folded = text.casefold()
    if 'текущее содержание:' in folded:
        return True
    if any(phrase in folded for phrase in _PROMPT_ECHOES):
        return True
    if re.search(r'(?i)\baccepted\s*=', text):
        return True
    label_hits = 0
    for raw_line in text.splitlines():
        line = raw_line.strip().casefold()
        if line.startswith(('class_name:', 'field_name:')):
            return True
        if any(line.startswith(label) for label in _PROMPT_LINE_LABELS):
            label_hits += 1
    if label_hits >= 2:
        return True
    compact = text.strip().casefold()
    if compact.startswith('тема:') and 'поле:' in compact:
        return True
    if sum(key in folded for key in _DATA_KEYS) >= 2:
        return True
    if any(token in folded for token in _PROMPT_IDENTIFIERS):
        return True
    return False


def check_field(response: FieldResponseDTO) -> None:
    contents = response.new_contents.strip()
    question = response.new_question.strip()
    if response.accepted:
        if not contents:
            raise ResponseConsistencyError(
                'при accepted=true содержание поля должно быть непустым'
            )
        if question:
            raise ResponseConsistencyError('при accepted=true вопрос должен быть пустым')
    elif not question:
        raise ResponseConsistencyError('при accepted=false нужен непустой вопрос')
    problem = field_contents_problem(response.new_contents)
    if problem:
        raise ResponseConsistencyError(problem)
