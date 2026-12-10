"""Диалоговое заполнение заявки.

Логика классификации и полей перенесена из прототипа. Вместо консольного цикла
сервис меняет `ChatStateDTO` и останавливается, когда нужен следующий ответ
пользователя или заявка записана. Состояние диалога в атрибутах сервиса не хранится.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from threading import Event
from typing import TypeVar
from uuid import uuid4

from loguru import logger
from pydantic import BaseModel, ValidationError

from src.clients.client_protocol import ClientProtocol
from src.clients.ollama_client import OllamaChatResult, OllamaClient
from src.dto.ai_agent_dto import (
    AgentTurnDTO,
    ChatStage,
    ChatStateDTO,
    ClassificationResponseDTO,
    FieldDefinitionDTO,
    FieldResponseDTO,
    FieldStateDTO,
    FormDefinitionDTO,
    MessageDTO,
    ProgressWatchDTO,
    check_classification,
    check_field,
    classification_json_schema,
)
from src.dto.form_dto import FormWithFieldsDTO
from src.dto.ticket_dto import TicketSubmissionCreateDTO
from src.services.data_service import DataService
from src.services.service_protocol import ServiceProtocol
from src.tools.promt_holder import classification_system_message, field_system_message


T = TypeVar('T', bound=BaseModel)

OPENING_MESSAGE = 'Опишите вашу проблему.'

_REQUESTER_NAME_FIELDS = frozenset({
    'имя', 'имя пользователя', 'фио', 'ф.и.о.', 'полное имя',
    'имя и фамилия', 'фамилия и имя', 'name', 'full name', 'customer name',
})

STAGNATION_NOTE = (
    'Нет прогресса: тот же вопрос уже задавался.\n'
    'Учти последний ответ пользователя.\n'
    'Если сведений недостаточно, задай один более конкретный вопрос.\n'
    'Не повторяй предыдущий вопрос дословно.'
)

_ERROR_TEXT = {
    'no_forms': 'Нет доступных форм для заполнения заявки.',
    'ambiguous_forms': 'Не удалось начать диалог: названия форм должны быть уникальными.',
    'ollama_unavailable': 'Не удалось получить ответ от ИИ-ассистента.',
    'model_response': 'Не удалось получить корректный ответ от ИИ-ассистента.',
    'classification_stagnation': 'Не удалось определить тему заявки: уточняющий вопрос повторяется.',
    'classification_limit': 'Не удалось определить тему заявки: превышено число уточнений.',
    'field_stagnation': 'Не удалось заполнить заявку: вопрос по полю повторяется.',
    'field_limit': 'Не удалось заполнить заявку: превышено число уточнений.',
    'ticket_save_failed': 'Не удалось сохранить заявку.',
    'empty_message': 'Введите непустой ответ.',
    'dialogue_finished': 'Диалог уже завершён.',
    'internal': 'Не удалось обработать сообщение.',
}

_THINK_BLOCK = re.compile(r'<think>.*?</think>', re.DOTALL | re.IGNORECASE)
_THINK_TAG = re.compile(r'</?think>', re.IGNORECASE)
_CANCEL_EVENT: ContextVar[Event | None] = ContextVar('chat_cancel_event', default=None)


class DialogueCancelled(Exception):
    """Соединение закрыто, пока выполнялся синхронный шаг."""


class ModelResponseError(Exception):
    """Ответ модели не удалось принять после повторов. Заявка не записывается."""

    def __init__(self, detail: str, attempts: list[AttemptRecord]):
        super().__init__(detail)
        self.attempts = attempts


class OllamaUnavailable(Exception):
    """Ollama не ответила. Заявка не записывается."""

    def __init__(self, detail: str, attempts: list[AttemptRecord] | None = None):
        super().__init__(detail)
        self.attempts = attempts or []


@dataclass
class AttemptRecord:
    raw: str
    elapsed_seconds: float
    prompt_tokens: int
    output_tokens: int
    tokens_per_second: float | None
    validation_ok: bool
    validation_detail: str
    accepted: bool | None
    contents: str | None
    eval_duration_ns: int = 0
    prompt_eval_duration_ns: int = 0
    load_duration_ns: int = 0
    total_duration_ns: int = 0


def normalize_progress_text(value: str) -> str:
    return ' '.join(value.split()).casefold()


def _pair_key(contents: str, question: str) -> str:
    return json.dumps(
        [normalize_progress_text(contents), normalize_progress_text(question)],
        ensure_ascii=False,
    )


def _json_text(content: str) -> str:
    text = _THINK_BLOCK.sub('', content)
    text = _THINK_TAG.sub('', text).strip()
    if text.startswith('```'):
        lines = text.splitlines()
        if lines and lines[0].startswith('```'):
            lines = lines[1:]
        if lines and lines[-1].startswith('```'):
            lines = lines[:-1]
        text = '\n'.join(lines).strip()
    return text


def _public_error(error: Exception) -> str:
    """Короткая причина для повторного запроса модели. Пользователю не показывается."""
    if isinstance(error, ValidationError):
        first = error.errors()[0]
        if first.get('type') == 'json_invalid':
            return 'некорректный JSON'
        loc = '.'.join(str(part) for part in first.get('loc', ()))
        place = f'{loc}: ' if loc else ''
        return f'DTO: {place}{first.get("msg", "ошибка")}'
    if isinstance(error, json.JSONDecodeError):
        return 'некорректный JSON'
    return str(error).strip() or error.__class__.__name__


def _rejection_note(error: Exception, response_type: type) -> str:
    """Короткая причина для одной повторной попытки. В историю диалога не пишется."""
    reason = _public_error(error)
    fields = getattr(response_type, 'model_fields', {})
    is_field = 'new_contents' in fields
    lowered = reason.casefold()
    if is_field and ('служебн' in lowered or 'объект ответа' in lowered):
        hint = 'Верни только значение текущего поля.'
    elif 'json' in lowered or lowered.startswith('dto'):
        hint = 'Верни один JSON-объект по схеме, без пояснений.'
    elif is_field:
        hint = 'Исправь ответ: чистое значение поля или один вопрос только по этому полю.'
    else:
        hint = 'Верни тему из списка или один короткий вопрос. Не заполняй форму.'
    return (
        'Предыдущий ответ отклонён.\n'
        f'Причина: {reason}.\n'
        f'{hint}'
    )


def _snapshot(parsed: BaseModel | None) -> tuple[bool | None, str | None]:
    if parsed is None:
        return None, None
    accepted_value = getattr(parsed, 'accepted', None)
    accepted = accepted_value if isinstance(accepted_value, bool) else None
    contents_value = getattr(parsed, 'new_contents', None)
    contents = contents_value if isinstance(contents_value, str) else None
    return accepted, contents


class AiAgentService(ServiceProtocol):
    """Классификация темы, заполнение полей и запись готовой заявки."""

    def __init__(
        self,
        ollama_client: OllamaClient,
        data_service: DataService,
        max_retries: int,
        max_stagnation_iterations: int,
        max_classification_iterations: int,
        max_field_iterations: int,
        debug: bool,
    ):
        self.ollama_client = ollama_client
        self.data_service = data_service
        self.max_retries = max_retries
        self.max_stagnation_iterations = max_stagnation_iterations
        self.max_classification_iterations = max_classification_iterations
        self.max_field_iterations = max_field_iterations
        self.debug = debug
        self.initialized = False

    def on_startup_initialization(self) -> None:
        """Готовность сервиса. Доступность Ollama проверяет клиент на своём старте."""
        self.initialized = True
        logger.info('AiAgentService: initialized.')

    def create_session(self) -> tuple[ChatStateDTO, AgentTurnDTO]:
        """Снимок форм и первое сообщение ассистента. Модель на этом шаге не вызывается."""
        if not self.initialized:
            raise self.ServiceNotInitolizedException('AiAgentService: service is not initialized')
        forms, problem = self._suitable_forms()
        state = ChatStateDTO(
            session_id=uuid4(),
            forms=forms,
            stage=ChatStage.CLASSIFICATION,
        )
        if problem is not None:
            state.stage = ChatStage.FAILED
            state.failure_code = problem
            logger.warning(f'AiAgentService: dialogue {state.session_id} cannot start: {problem}')
            return state, AgentTurnDTO(type='error', code=problem, content=_ERROR_TEXT[problem])
        state.messages.append(MessageDTO(role='assistant', content=OPENING_MESSAGE))
        logger.info(f'AiAgentService: dialogue {state.session_id} started, forms={len(forms)}')
        return state, AgentTurnDTO(type='message', content=OPENING_MESSAGE)

    def process_message(
        self,
        state: ChatStateDTO,
        message: str,
        cancel_event: Event | None = None,
    ) -> AgentTurnDTO:
        """Обрабатывает реплику пользователя, пока не понадобится следующий ответ или заявка не будет готова."""
        if not self.initialized:
            raise self.ServiceNotInitolizedException('AiAgentService: service is not initialized')
        token = _CANCEL_EVENT.set(cancel_event)
        try:
            return self._process_message(state, message)
        except DialogueCancelled:
            logger.info(f'AiAgentService: dialogue {state.session_id} cancelled')
            return AgentTurnDTO(type='cancelled')
        except OllamaUnavailable as error:
            logger.error(
                f'AiAgentService: Ollama is unavailable for dialogue {state.session_id}: {error}'
            )
            return self._fail(state, 'ollama_unavailable', _ERROR_TEXT['ollama_unavailable'])
        except ModelResponseError as error:
            logger.error(
                f'AiAgentService: model response rejected for dialogue {state.session_id}: {error}'
            )
            return self._fail(state, 'model_response', _ERROR_TEXT['model_response'])
        finally:
            _CANCEL_EVENT.reset(token)

    def _process_message(self, state: ChatStateDTO, message: str) -> AgentTurnDTO:
        if state.stage in (ChatStage.COMPLETED, ChatStage.FAILED):
            return AgentTurnDTO(
                type='error',
                code='dialogue_finished',
                content=_ERROR_TEXT['dialogue_finished'],
            )
        text = message.strip()
        if not text:
            return AgentTurnDTO(
                type='error',
                code='empty_message',
                content=_ERROR_TEXT['empty_message'],
            )
        logger.info(
            f'AiAgentService: dialogue {state.session_id} message in stage {state.stage.value}'
        )
        if self.debug:
            logger.debug(f'AiAgentService: dialogue {state.session_id} user text: {text}')
        user = MessageDTO(role='user', content=text)
        state.messages.append(user)
        if state.stage is ChatStage.CLASSIFICATION:
            state.classification_history.append(user)
            return self._classify_until_blocked(state)
        if state.stage is ChatStage.FIELD:
            if state.selected_form_id is None or state.current_field_index >= len(state.fields):
                return self._fail(state, 'internal', _ERROR_TEXT['internal'])
            state.fields[state.current_field_index].field_history.append(user)
            return self._fill_until_blocked(state)
        return self._fail(state, 'internal', _ERROR_TEXT['internal'])

    def _suitable_forms(self) -> tuple[list[FormDefinitionDTO], str | None]:
        """Оставляет формы, которые можно однозначно классифицировать и заполнить."""
        suitable: list[FormDefinitionDTO] = []
        for form in self.data_service.list_forms():
            definition = self._form_definition(form)
            if definition is None:
                continue
            suitable.append(definition)
        if not suitable:
            return [], 'no_forms'
        names = [form.class_name for form in suitable]
        if len(names) != len(set(names)):
            return suitable, 'ambiguous_forms'
        return suitable, None

    def _form_definition(self, form: FormWithFieldsDTO) -> FormDefinitionDTO | None:
        if not form.name.strip():
            logger.warning(f'AiAgentService: form {form.id} has an empty name')
            return None
        ordered = sorted(form.fields, key=lambda item: (item.position, str(item.id)))
        fields: list[FieldDefinitionDTO] = []
        names: list[str] = []
        for field in ordered:
            if not field.title.strip():
                continue
            fields.append(FieldDefinitionDTO(
                id=field.id,
                name=field.title,
                requirement=field.requirements,
                position=field.position,
            ))
            names.append(field.title)
        if not fields or len(names) != len(set(names)):
            logger.warning(f'AiAgentService: form {form.id} has no suitable fields')
            return None
        return FormDefinitionDTO(
            id=form.id,
            class_name=form.name,
            description=form.requirements,
            fields=fields,
        )

    def _classify_until_blocked(self, state: ChatStateDTO) -> AgentTurnDTO:
        limit = self.max_classification_iterations
        names = {form.class_name for form in state.forms}
        schema = classification_json_schema([form.class_name for form in state.forms])
        while state.classification_iteration < limit:
            if self._is_cancelled():
                raise DialogueCancelled()
            state.classification_iteration += 1
            response = self._call(
                state,
                cycle=1,
                iteration=state.classification_iteration,
                field_name=None,
                previous_contents=None,
                messages=self._classification_messages(state),
                response_type=ClassificationResponseDTO,
                response_schema=schema,
                check=lambda item: check_classification(item, names),
            )
            if self._is_cancelled():
                raise DialogueCancelled()
            if response.accepted:
                self._accept_form(state, response)
                return self._fill_until_blocked(state)
            question = response.new_question.strip()
            key = normalize_progress_text(question)
            if state.progress.observe(key) >= self.max_stagnation_iterations:
                state.stats.stagnation_triggers += 1
                if state.progress.recovery_used or state.classification_iteration >= limit:
                    return self._fail(
                        state,
                        'classification_stagnation',
                        _ERROR_TEXT['classification_stagnation'],
                    )
                state.progress.recovery_used = True
                state.classification_iteration += 1
                if self._is_cancelled():
                    raise DialogueCancelled()
                logger.info(
                    f'AiAgentService: dialogue {state.session_id} repeats classification'
                )
                response = self._call(
                    state,
                    cycle=1,
                    iteration=state.classification_iteration,
                    field_name=None,
                    previous_contents=None,
                    messages=self._classification_messages(state),
                    response_type=ClassificationResponseDTO,
                    response_schema=schema,
                    check=lambda item: check_classification(item, names),
                    note=STAGNATION_NOTE,
                )
                if self._is_cancelled():
                    raise DialogueCancelled()
                if response.accepted:
                    self._accept_form(state, response)
                    return self._fill_until_blocked(state)
                question = response.new_question.strip()
                new_key = normalize_progress_text(question)
                if new_key == key:
                    return self._fail(
                        state,
                        'classification_stagnation',
                        _ERROR_TEXT['classification_stagnation'],
                    )
                state.progress.observe(new_key)
            if state.classification_iteration >= limit:
                break
            return self._ask(state, question, ChatStage.CLASSIFICATION, None)
        return self._fail(state, 'classification_limit', _ERROR_TEXT['classification_limit'])

    def _accept_form(self, state: ChatStateDTO, response: ClassificationResponseDTO) -> None:
        if response.class_name is None:
            raise RuntimeError(
                f'AiAgentService: dialogue {state.session_id} classified without a class'
            )
        matches = [form for form in state.forms if form.class_name == response.class_name]
        if len(matches) != 1:
            raise RuntimeError(
                f'AiAgentService: dialogue {state.session_id} class {response.class_name!r} is not unique'
            )
        form = matches[0]
        state.selected_form_id = form.id
        state.classification_history = [
            message.model_copy(deep=True) for message in state.classification_history
        ]
        state.fields = [
            FieldStateDTO(definition=field.model_copy(deep=True))
            for field in form.fields
        ]
        state.stage = ChatStage.FIELD
        state.current_field_index = 0
        state.current_field_id = form.fields[0].id if form.fields else None
        state.field_iteration = 0
        state.progress = ProgressWatchDTO()
        logger.info(f'AiAgentService: dialogue {state.session_id} selected form {form.id}')

    def _fill_until_blocked(self, state: ChatStateDTO) -> AgentTurnDTO:
        while state.current_field_index < len(state.fields):
            field = state.fields[state.current_field_index]
            state.current_field_id = field.definition.id
            outcome = self._fill_field_until_blocked(state, field)
            if outcome is not None:
                return outcome
            state.current_field_index += 1
            state.field_iteration = 0
            state.progress = ProgressWatchDTO()
        state.current_field_id = None
        return self._finalize(state)

    def _fill_field_until_blocked(
        self,
        state: ChatStateDTO,
        field: FieldStateDTO,
    ) -> AgentTurnDTO | None:
        limit = self.max_field_iterations
        schema = FieldResponseDTO.model_json_schema()
        while state.field_iteration < limit:
            if self._is_cancelled():
                raise DialogueCancelled()
            state.field_iteration += 1
            previous = field.current_contents
            response = self._call(
                state,
                cycle=2,
                iteration=state.field_iteration,
                field_name=field.definition.name,
                previous_contents=previous,
                messages=self._field_messages(state, field),
                response_type=FieldResponseDTO,
                response_schema=schema,
                check=check_field,
            )
            if self._is_cancelled():
                raise DialogueCancelled()
            if self._apply_field_response(state, field, response):
                return None
            question = response.new_question.strip()
            pair = _pair_key(field.current_contents, question)
            if state.progress.observe(pair) >= self.max_stagnation_iterations:
                state.stats.stagnation_triggers += 1
                if state.progress.recovery_used or state.field_iteration >= limit:
                    return self._fail(state, 'field_stagnation', _ERROR_TEXT['field_stagnation'])
                state.progress.recovery_used = True
                state.field_iteration += 1
                if self._is_cancelled():
                    raise DialogueCancelled()
                logger.info(
                    f'AiAgentService: dialogue {state.session_id} repeats field {field.definition.id}'
                )
                response = self._call(
                    state,
                    cycle=2,
                    iteration=state.field_iteration,
                    field_name=field.definition.name,
                    previous_contents=field.current_contents,
                    messages=self._field_messages(state, field),
                    response_type=FieldResponseDTO,
                    response_schema=schema,
                    check=check_field,
                    note=STAGNATION_NOTE,
                )
                if self._is_cancelled():
                    raise DialogueCancelled()
                if self._apply_field_response(state, field, response):
                    return None
                question = response.new_question.strip()
                new_pair = _pair_key(field.current_contents, question)
                if new_pair == pair:
                    return self._fail(state, 'field_stagnation', _ERROR_TEXT['field_stagnation'])
                state.progress.observe(new_pair)
            if state.field_iteration >= limit:
                break
            return self._ask(state, question, ChatStage.FIELD, field)
        return self._fail(state, 'field_limit', _ERROR_TEXT['field_limit'])

    def _apply_field_response(
        self,
        state: ChatStateDTO,
        field: FieldStateDTO,
        response: FieldResponseDTO,
    ) -> bool:
        field.current_contents = response.new_contents.strip()
        if not response.accepted:
            return False
        field.accepted = True
        if not field.field_history:
            state.stats.auto_filled_fields += 1
            logger.info(
                f'AiAgentService: dialogue {state.session_id} field {field.definition.id} filled automatically'
            )
        else:
            logger.info(
                f'AiAgentService: dialogue {state.session_id} field {field.definition.id} accepted'
            )
        return True

    def _ask(
        self,
        state: ChatStateDTO,
        question: str,
        stage: ChatStage,
        field: FieldStateDTO | None,
    ) -> AgentTurnDTO:
        state.stage = stage
        state.stats.clarifying_questions += 1
        assistant = MessageDTO(role='assistant', content=question)
        if stage is ChatStage.CLASSIFICATION:
            state.classification_history.append(assistant)
        elif field is not None:
            field.field_history.append(assistant)
        state.messages.append(MessageDTO(role='assistant', content=question))
        logger.info(f'AiAgentService: dialogue {state.session_id} asks in stage {stage.value}')
        return AgentTurnDTO(type='message', content=question)

    def _finalize(self, state: ChatStateDTO) -> AgentTurnDTO:
        if self._is_cancelled():
            raise DialogueCancelled()
        if state.ticket_id is not None:
            return self._completed_turn(state)
        if not state.fields or not all(field.accepted for field in state.fields):
            return self._fail(state, 'field_limit', _ERROR_TEXT['field_limit'])
        form = self._selected_form(state)
        form_data = self._form_data(state)
        requester_name = next((
            field['value']
            for field in form_data.values()
            if normalize_progress_text(field['name']) in _REQUESTER_NAME_FIELDS
        ), None)
        try:
            ticket = self.data_service.submit_ticket(TicketSubmissionCreateDTO(
                form_id=form.id,
                subject=form.class_name,
                message='\n'.join(f"{field['name']}: {field['value']}" for field in form_data.values()),
                u_name=requester_name,
                form_data=form_data,
            ))
        except Exception as error:
            logger.error(
                f'AiAgentService: failed to save ticket for dialogue {state.session_id}: {error}'
            )
            return self._fail(state, 'ticket_save_failed', _ERROR_TEXT['ticket_save_failed'])
        state.ticket_id = ticket.id
        state.stage = ChatStage.COMPLETED
        state.current_field_id = None
        logger.info(f'AiAgentService: ticket {ticket.id} created for dialogue {state.session_id}')
        if self.debug:
            self._log_stats(state)
        return self._completed_turn(state)

    def _completed_turn(self, state: ChatStateDTO) -> AgentTurnDTO:
        form = self._selected_form(state)
        if state.ticket_id is None:
            raise RuntimeError(f'AiAgentService: dialogue {state.session_id} has no ticket')
        return AgentTurnDTO(
            type='completed',
            content='Заявка успешно создана.',
            ticket_id=state.ticket_id,
            form_id=form.id,
            form_data=self._form_data(state),
        )

    def _form_data(self, state: ChatStateDTO) -> dict[str, dict[str, str]]:
        return {
            str(field.definition.id): {
                'name': field.definition.name,
                'value': field.current_contents,
            }
            for field in state.fields
        }

    def _selected_form(self, state: ChatStateDTO) -> FormDefinitionDTO:
        for form in state.forms:
            if form.id == state.selected_form_id:
                return form
        raise RuntimeError(f'AiAgentService: dialogue {state.session_id} has no selected form')

    def _fail(self, state: ChatStateDTO, code: str, content: str) -> AgentTurnDTO:
        state.stage = ChatStage.FAILED
        state.failure_code = code
        logger.error(f'AiAgentService: dialogue {state.session_id} failed with {code}')
        if self.debug:
            self._log_stats(state)
        return AgentTurnDTO(type='error', code=code, content=content)

    def _classification_messages(self, state: ChatStateDTO) -> list[MessageDTO]:
        return [
            classification_system_message(state.forms),
            *state.classification_history,
        ]

    def _field_messages(self, state: ChatStateDTO, field: FieldStateDTO) -> list[MessageDTO]:
        form = self._selected_form(state)
        system = field_system_message(
            class_name=form.class_name,
            field_name=field.definition.name,
            field_requirement=field.definition.requirement,
            current_contents=field.current_contents,
        )
        return [
            system,
            *state.classification_history,
            *field.field_history,
        ]

    def _call(
        self,
        state: ChatStateDTO,
        *,
        cycle: int,
        iteration: int,
        field_name: str | None,
        previous_contents: str | None,
        messages: list[MessageDTO],
        response_type: type[T],
        response_schema: dict,
        check: Callable[[T], None],
        note: str | None = None,
    ) -> T:
        if self._is_cancelled():
            raise DialogueCancelled()
        outgoing = messages
        if note:
            outgoing = [*messages, MessageDTO(role='user', content=note)]
        try:
            parsed, attempts = self._request(outgoing, response_type, response_schema, check)
        except (ModelResponseError, OllamaUnavailable) as error:
            self._absorb(state, cycle, error.attempts)
            self._log_debug(cycle, iteration, field_name, previous_contents, error.attempts)
            raise
        self._absorb(state, cycle, attempts)
        self._log_debug(cycle, iteration, field_name, previous_contents, attempts)
        return parsed

    def _request(
        self,
        messages: list[MessageDTO],
        response_type: type[T],
        schema: dict,
        check: Callable[[T], None] | None,
    ) -> tuple[T, list[AttemptRecord]]:
        attempts: list[AttemptRecord] = []
        connection_failures = 0
        rejection_note: str | None = None
        total_attempts = max(self.max_retries, 0) + 1
        for _ in range(total_attempts):
            if self._is_cancelled():
                raise DialogueCancelled()
            outgoing = list(messages)
            if rejection_note:
                outgoing.append(MessageDTO(role='user', content=rejection_note))
            started = time.perf_counter()
            try:
                result = self.ollama_client.chat(
                    [message.model_dump() for message in outgoing],
                    response_format=schema,
                )
            except ClientProtocol.ClientNotInitializedException as error:
                raise OllamaUnavailable('Ollama client is not initialized', attempts) from error
            except ClientProtocol.ClientUnmatchedException as error:
                raise OllamaUnavailable('Ollama client is not configured', attempts) from error
            except ClientProtocol.ClientUnreachableException:
                elapsed = time.perf_counter() - started
                attempts.append(self._failed_attempt(elapsed, 'no response from Ollama'))
                connection_failures += 1
                rejection_note = None
                continue
            except ClientProtocol.BadClientResponceException as error:
                elapsed = time.perf_counter() - started
                attempts.append(self._failed_attempt(elapsed, _public_error(error)))
                rejection_note = _rejection_note(error, response_type)
                continue
            elapsed = time.perf_counter() - started
            parsed: T | None = None
            try:
                if not result.content.strip():
                    raise ValueError('пустой ответ модели')
                parsed = response_type.model_validate_json(_json_text(result.content))
                if check is not None:
                    check(parsed)
            except Exception as error:
                attempts.append(self._attempt_from_result(
                    result,
                    elapsed,
                    ok=False,
                    detail=_public_error(error),
                    parsed=parsed,
                ))
                rejection_note = _rejection_note(error, response_type)
                continue
            attempts.append(self._attempt_from_result(
                result,
                elapsed,
                ok=True,
                detail='успешно',
                parsed=parsed,
            ))
            return parsed, attempts
        if attempts and connection_failures == len(attempts):
            raise OllamaUnavailable(attempts[-1].validation_detail, attempts)
        detail = attempts[-1].validation_detail if attempts else 'нет ответа модели'
        raise ModelResponseError(detail, attempts)

    def _failed_attempt(self, elapsed: float, detail: str) -> AttemptRecord:
        return AttemptRecord(
            raw='',
            elapsed_seconds=elapsed,
            prompt_tokens=0,
            output_tokens=0,
            tokens_per_second=None,
            validation_ok=False,
            validation_detail=detail,
            accepted=None,
            contents=None,
        )

    def _attempt_from_result(
        self,
        result: OllamaChatResult,
        elapsed: float,
        ok: bool,
        detail: str,
        parsed: BaseModel | None,
    ) -> AttemptRecord:
        accepted, contents = _snapshot(parsed)
        return AttemptRecord(
            raw=result.content,
            elapsed_seconds=elapsed,
            prompt_tokens=result.prompt_tokens,
            output_tokens=result.output_tokens,
            tokens_per_second=result.tokens_per_second,
            validation_ok=ok,
            validation_detail=detail,
            accepted=accepted,
            contents=contents,
            eval_duration_ns=result.eval_duration_ns,
            prompt_eval_duration_ns=result.prompt_eval_duration_ns,
            load_duration_ns=result.load_duration_ns,
            total_duration_ns=result.total_duration_ns,
        )

    def _absorb(self, state: ChatStateDTO, cycle: int, attempts: list[AttemptRecord]) -> None:
        for record in attempts:
            state.stats.requests += 1
            if cycle == 1:
                state.stats.classification_requests += 1
            else:
                state.stats.field_requests += 1
            state.stats.total_seconds += record.elapsed_seconds
            state.stats.prompt_tokens += record.prompt_tokens
            state.stats.output_tokens += record.output_tokens
            if record.eval_duration_ns > 0 and record.output_tokens:
                state.stats.timed_output_tokens += record.output_tokens
                state.stats.eval_duration_ns += record.eval_duration_ns
            if not record.validation_ok:
                state.stats.errors += 1
        if len(attempts) > 1:
            state.stats.retries += len(attempts) - 1

    def _log_debug(
        self,
        cycle: int,
        iteration: int,
        field_name: str | None,
        previous_contents: str | None,
        attempts: list[AttemptRecord],
    ) -> None:
        if not self.debug:
            return
        label = field_name or '-'
        for index, record in enumerate(attempts, start=1):
            raw = record.raw if record.raw else '-'
            validation = 'ok' if record.validation_ok else record.validation_detail
            previous = '-' if previous_contents is None else previous_contents
            new_contents = '-' if record.contents is None else record.contents
            accepted = '-' if record.accepted is None else str(record.accepted).lower()
            speed = ''
            if record.tokens_per_second is not None:
                speed = f' speed={record.tokens_per_second:.1f}'
            logger.debug(
                f'AiAgentService: cycle={cycle} iteration={iteration} attempt={index} '
                f'field={label} validation={validation} accepted={accepted} '
                f'elapsed={record.elapsed_seconds:.2f}s '
                f'prompt_tokens={record.prompt_tokens} output_tokens={record.output_tokens}{speed}'
            )
            logger.debug(f'AiAgentService: contents {previous!r} -> {new_contents!r}')
            logger.debug(f'AiAgentService: model json: {raw}')

    def _log_stats(self, state: ChatStateDTO) -> None:
        stats = state.stats
        average = stats.total_seconds / stats.requests if stats.requests else 0.0
        filled = sum(1 for field in state.fields if field.accepted)
        unfilled = len(state.fields) - filled
        if stats.eval_duration_ns > 0 and stats.timed_output_tokens:
            speed = stats.timed_output_tokens / (stats.eval_duration_ns / 1_000_000_000)
            speed_text = f'{speed:.1f} tok/s'
        else:
            speed_text = 'n/a'
        logger.debug(
            f'AiAgentService: dialogue {state.session_id} stats '
            f'requests={stats.requests} classification={stats.classification_requests} '
            f'fields={stats.field_requests} auto={stats.auto_filled_fields} '
            f'filled={filled} unfilled={unfilled} questions={stats.clarifying_questions} '
            f'errors={stats.errors} retries={stats.retries} '
            f'stagnation={stats.stagnation_triggers} '
            f'seconds={stats.total_seconds:.2f} average={average:.2f} '
            f'prompt_tokens={stats.prompt_tokens} output_tokens={stats.output_tokens} '
            f'speed={speed_text} completed={state.stage is ChatStage.COMPLETED}'
        )

    def _is_cancelled(self) -> bool:
        event = _CANCEL_EVENT.get()
        return event is not None and event.is_set()
