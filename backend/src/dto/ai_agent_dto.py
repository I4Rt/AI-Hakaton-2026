"""Контракты сервиса агента.

Это вход и выход методов сервиса, не ответы API.
Методы, которые возвращают bool, ответный DTO не используют.
"""

from pydantic import BaseModel, Field


class FieldCheckDTO(BaseModel):
    """Поле и требование, которому должно соответствовать его содержание."""
    field:       str
    requirement: str


class ValidateInfoDTO(BaseModel):
    """Полезность ответа пользователя относительно текущего поля.

    `field_content` может быть пустой строкой: поле ещё не заполнено.
    """
    field_content: str
    requirement:   str
    user_answer:   str


class ExtandFieldDTO(BaseModel):
    """Данные для дополнения содержания поля ответом пользователя."""
    field_content: str
    requirement:   str
    user_answer:   str


class ExtandFieldResultDTO(BaseModel):
    """Новое содержание поля."""
    field_content: str


class RephraseQuestuionDTO(BaseModel):
    """Данные для нового вопроса по полю.

    `previous_answers` может быть пустым.
    """
    field_content:    str
    requirement:      str
    previous_answers: list[str] = Field(default_factory=list)


class RephraseQuestuionResultDTO(BaseModel):
    """Вопрос, который нужно показать пользователю."""
    question: str


class BackFormDTO(BaseModel):
    """Форма-кандидат: идентификатор и текстовое описание темы."""
    form_id:     str
    description: str


class SuggestBackFormDTO(BaseModel):
    """Вход выбора формы по сообщению пользователя.

    `previous_answers` может быть пустым.
    """
    user_message:     str
    forms:            list[BackFormDTO]
    previous_answers: list[str] = Field(default_factory=list)


class SuggestBackFormResultDTO(BaseModel):
    """Результат выбора темы.

    Тема определена: `form` — элемент переданного списка, `question` пустой.
    Тема не определена: `question` — наводящий вопрос, `form` пустой.
    """
    determined: bool
    form:       BackFormDTO | None = None
    question:   str | None         = None
