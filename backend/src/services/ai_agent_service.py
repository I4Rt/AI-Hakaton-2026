"""Сервис агента сбора обращения.

Методы готовят один шаг диалога: проверка поля, полезность ответа,
дополнение поля, новый вопрос и выбор формы. Общий цикл обработки
сообщения собирает их снаружи. Запись результата — через `DataService`,
сам агент в хранилище не пишет.

Каждый вызов модели не хранит историю: `OllamaClient.complete` получает
системный промпт и собранный текст пользователя. Промпты пока пустые.
"""

from typing import NoReturn

from loguru import logger

from src.clients.client_protocol import ClientProtocol
from src.clients.ollama_client import OllamaClient
from src.dto.ai_agent_dto import (
    BackFormDTO,
    ExtandFieldDTO,
    ExtandFieldResultDTO,
    FieldCheckDTO,
    RephraseQuestuionDTO,
    RephraseQuestuionResultDTO,
    SuggestBackFormDTO,
    SuggestBackFormResultDTO,
    ValidateInfoDTO,
)
from src.services.data_service import DataService
from src.services.service_protocol import ServiceProtocol
from src.tools.promt_holder import PromtHolder


def section(title: str, body: str) -> str:
    """Один блок пользовательского сообщения: заголовок и значение, в том числе пустое."""
    return f'{title}:\n{body}'


def numbered(items: list[str]) -> str:
    """Нумерует строки с 1. Пустой список остаётся пустой строкой."""
    return '\n'.join(
        f'{number}. {item}'
        for number, item in enumerate(items, start=1)
    )


def numbered_forms(forms: list[BackFormDTO]) -> str:
    """Нумерует описания форм с 1. Номер совпадает с ответом модели при выборе формы."""
    return '\n'.join(
        f'{number}. {form.description}'
        for number, form in enumerate(forms, start=1)
    )


def join_sections(parts: list[str]) -> str:
    return '\n\n'.join(parts)


def parse_bool_answer(raw: str) -> bool:
    """Принимает только `true` или `false`, без пояснений вокруг."""
    token = raw.strip().lower()
    if token == 'true':
        return True
    if token == 'false':
        return False
    raise ValueError(raw)


def parse_text_answer(raw: str) -> str:
    """Непустой текст ответа модели без краевых пробелов."""
    text = raw.strip()
    if not text:
        raise ValueError(raw)
    return text


def parse_form_index(raw: str, form_count: int) -> int:
    """Порядковый номер формы с 1. В строке не должно быть ничего, кроме номера."""
    token = raw.strip()
    if not token.isascii() or not token.isdigit():
        raise ValueError(raw)
    index = int(token)
    if index < 1 or index > form_count:
        raise ValueError(raw)
    return index


class AiAgentService(ServiceProtocol):
    """Вызовы модели и разбор её ответа для шагов диалога."""

    class InvalidModelAnswerException(ServiceProtocol.ServiceException):
        """Модель вернула текст, который нельзя разобрать в контракт метода.

        Исключение поднимается после записи в лог: по нему видно, какой
        запрос разобрать не удалось.
        """

    def __init__(
        self,
        ollama_client: OllamaClient,
        data_service: DataService,
    ):
        self.ollama_client = ollama_client
        self.data_service = data_service
        self.initialized = False

    def on_startup_initialization(self) -> None:
        """Готовность сервиса. Доступность Ollama проверяет клиент на своём старте."""
        self.initialized = True
        logger.info('AiAgentService: initialized.')

    def check_field_requirement(self, request: FieldCheckDTO) -> bool:
        """True, если текущее поле удовлетворяет требованию."""
        raw = self._call_model(
            prompt       = PromtHolder.CHECK_FIELD_REQUIREMENT,
            user_message = join_sections([
                section('Поле', request.field),
                section('Требование', request.requirement),
            ]),
        )
        matched = self._require_bool(
            operation = 'check_field_requirement',
            raw       = raw,
        )
        logger.info(f'AiAgentService.check_field_requirement: matched={matched}')
        return matched

    def validate_info(self, request: ValidateInfoDTO) -> bool:
        """True, если ответ пользователя полезен для заполнения поля."""
        raw = self._call_model(
            prompt       = PromtHolder.VALIDATE_INFO,
            user_message = join_sections([
                section('Содержание поля', request.field_content),
                section('Требование', request.requirement),
                section('Ответ пользователя', request.user_answer),
            ]),
        )
        useful = self._require_bool(
            operation = 'validate_info',
            raw       = raw,
        )
        logger.info(f'AiAgentService.validate_info: useful={useful}')
        return useful

    def extand_field(self, request: ExtandFieldDTO) -> ExtandFieldResultDTO:
        """Собирает новое содержание поля из текущего значения и ответа пользователя."""
        raw = self._call_model(
            prompt       = PromtHolder.EXTAND_FIELD,
            user_message = join_sections([
                section('Содержание поля', request.field_content),
                section('Требование', request.requirement),
                section('Ответ пользователя', request.user_answer),
            ]),
        )
        field_content = self._require_text(
            operation = 'extand_field',
            raw       = raw,
        )
        logger.info('AiAgentService.extand_field: field content updated')
        return ExtandFieldResultDTO(field_content=field_content)

    def rephrase_questuion(self, request: RephraseQuestuionDTO) -> RephraseQuestuionResultDTO:
        """Возвращает новый вопрос по полю с учётом уже данных ответов."""
        raw = self._call_model(
            prompt       = PromtHolder.REPHRASE_QUESTUION,
            user_message = join_sections([
                section('Содержание поля', request.field_content),
                section('Требование', request.requirement),
                section('Предыдущие ответы', numbered(request.previous_answers)),
            ]),
        )
        question = self._require_text(
            operation = 'rephrase_questuion',
            raw       = raw,
        )
        logger.info('AiAgentService.rephrase_questuion: question prepared')
        return RephraseQuestuionResultDTO(question=question)

    def suggest_back_form(self, request: SuggestBackFormDTO) -> SuggestBackFormResultDTO:
        """Выбирает форму или возвращает наводящий вопрос.

        Сначала отдельный запрос решает, можно ли однозначно определить тему.
        Если нельзя — второй запрос синтезирует уточняющий вопрос, форма не выбирается.
        Если можно — второй запрос должен вернуть только порядковый номер формы.
        По этому номеру берётся элемент из переданного списка.
        """
        context = join_sections([
            section('Сообщение пользователя', request.user_message),
            section('Формы', numbered_forms(request.forms)),
            section('Предыдущие ответы', numbered(request.previous_answers)),
        ])
        can_determine = self._require_bool(
            operation = 'suggest_back_form',
            raw       = self._call_model(
                prompt       = PromtHolder.CAN_DETERMINE_FORM,
                user_message = context,
            ),
        )
        if not can_determine:
            question = self._require_text(
                operation = 'suggest_back_form',
                raw       = self._call_model(
                    prompt       = PromtHolder.SUGGEST_FORM_QUESTION,
                    user_message = context,
                ),
            )
            logger.info('AiAgentService.suggest_back_form: form is not determined')
            return SuggestBackFormResultDTO(
                determined = False,
                form       = None,
                question   = question,
            )

        if not request.forms:
            logger.error('AiAgentService.suggest_back_form: form list is empty')
            raise self.ValidationException(
                'AiAgentService.suggest_back_form: form list is empty'
            )

        index = self._require_index(
            operation  = 'suggest_back_form',
            raw        = self._call_model(
                prompt       = PromtHolder.DETERMINE_FORM_INDEX,
                user_message = context,
            ),
            form_count = len(request.forms),
        )
        form = request.forms[index - 1]
        logger.info(
            f'AiAgentService.suggest_back_form: form {form.form_id} determined at position {index}'
        )
        return SuggestBackFormResultDTO(
            determined = True,
            form       = form,
            question   = None,
        )

    def _call_model(self, prompt: PromtHolder, user_message: str) -> str:
        """Один запрос-ответ. Ошибки клиента переводятся в исключения сервиса."""
        if not self.initialized:
            raise self.ServiceNotInitolizedException(
                'AiAgentService: service is not initialized'
            )
        try:
            return self.ollama_client.complete(
                user_answer   = user_message,
                system_prompt = prompt.text,
            )
        except ClientProtocol.ClientNotInitializedException as error:
            logger.error(f'AiAgentService: Ollama client is not initialized: {error}')
            raise self.ServiceException(
                f'AiAgentService: Ollama client is not initialized ({error})'
            ) from error
        except ClientProtocol.ClientUnreachableException as error:
            logger.error(f'AiAgentService: Ollama is unreachable: {error}')
            raise self.StorageException(
                f'AiAgentService: Ollama is unreachable ({error})'
            ) from error
        except ClientProtocol.BadClientResponceException as error:
            logger.error(f'AiAgentService: Ollama returned a bad response: {error}')
            raise self.StorageException(
                f'AiAgentService: Ollama returned a bad response ({error})'
            ) from error
        except ClientProtocol.ClientUnmatchedException as error:
            logger.error(f'AiAgentService: Ollama client is not configured: {error}')
            raise self.ServiceException(
                f'AiAgentService: Ollama client is not configured ({error})'
            ) from error

    def _require_bool(self, operation: str, raw: str) -> bool:
        try:
            return parse_bool_answer(raw)
        except ValueError:
            self._reject_model_answer(
                operation = operation,
                raw       = raw,
                reason    = 'model answer is not true or false',
            )

    def _require_text(self, operation: str, raw: str) -> str:
        try:
            return parse_text_answer(raw)
        except ValueError:
            self._reject_model_answer(
                operation = operation,
                raw       = raw,
                reason    = 'model answer is empty',
            )

    def _require_index(self, operation: str, raw: str, form_count: int) -> int:
        try:
            return parse_form_index(raw, form_count)
        except ValueError:
            self._reject_model_answer(
                operation = operation,
                raw       = raw,
                reason    = 'model answer is not a form ordinal',
            )

    def _reject_model_answer(self, operation: str, raw: str, reason: str) -> NoReturn:
        logger.error(f'AiAgentService.{operation}: {reason}: {raw!r}')
        raise self.InvalidModelAnswerException(
            f'AiAgentService.{operation}: {reason}'
        )
