"""Публичный WebSocket диалога заполнения заявки.

Один сокет — один диалог — одна заявка. История живёт в `ChatStateDTO`
до отключения. Авторизация не требуется.
"""

import asyncio
import json
import threading
from typing import Annotated

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from loguru import logger
from pydantic import BaseModel, ValidationError

from src.depends import get_ai_agent_service
from src.dto.ai_agent_dto import (
    AgentTurnDTO,
    ChatCompletedDTO,
    ChatErrorDTO,
    ChatInboundDTO,
    ChatOutboundMessageDTO,
    ChatProcessingDTO,
    ChatStage,
)
from src.env_container import env_config
from src.services.ai_agent_service import AiAgentService


chat_router = APIRouter()

_NON_FATAL_ERROR_CODES = frozenset({'empty_message'})
_RAW_EXTRA_CHARS = 256


def _dump(payload: BaseModel) -> str:
    return json.dumps(payload.model_dump(mode='json'), ensure_ascii=False)


def _wire(turn: AgentTurnDTO) -> BaseModel:
    if turn.type == 'message':
        return ChatOutboundMessageDTO(content=turn.content)
    if turn.type == 'completed':
        if turn.ticket_id is None or turn.form_id is None:
            return ChatErrorDTO(code='internal', content='Не удалось обработать сообщение.')
        return ChatCompletedDTO(
            ticket_id=turn.ticket_id,
            form_id=turn.form_id,
            content=turn.content,
            form_data=turn.form_data,
        )
    return ChatErrorDTO(code=turn.code or 'internal', content=turn.content or 'Не удалось обработать сообщение.')


async def _send(websocket: WebSocket, payload: BaseModel) -> bool:
    try:
        await websocket.send_text(_dump(payload))
        return True
    except Exception:
        return False


@chat_router.websocket('/ws/chat')
async def chat_ws(
    websocket: WebSocket,
    ai_agent_service: Annotated[AiAgentService, Depends(get_ai_agent_service)],
):
    """Принимает реплики пользователя и отдаёт ответ ассистента или результат заявки."""
    await websocket.accept()
    cancel_event = threading.Event()
    incoming: asyncio.Queue[dict | None] = asyncio.Queue()
    session_id = None
    max_chars = env_config.chat_max_message_chars
    idle_seconds = env_config.chat_idle_timeout_seconds

    async def read_loop() -> None:
        try:
            while True:
                event = await websocket.receive()
                if event['type'] == 'websocket.disconnect':
                    cancel_event.set()
                    await incoming.put(None)
                    return
                await incoming.put(event)
        except WebSocketDisconnect:
            cancel_event.set()
            await incoming.put(None)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.warning(f'Chat websocket read failed: {error}')
            cancel_event.set()
            await incoming.put(None)

    reader = asyncio.create_task(read_loop())
    try:
        try:
            state, turn = await asyncio.to_thread(ai_agent_service.create_session)
        except Exception:
            logger.exception('Chat session was not created')
            await _send(websocket, ChatErrorDTO(
                code='internal',
                content='Не удалось обработать сообщение.',
            ))
            return
        session_id = state.session_id
        logger.info(f'Chat {session_id} connected')
        if not await _send(websocket, _wire(turn)):
            return
        if turn.type != 'message':
            return

        while True:
            try:
                event = await asyncio.wait_for(incoming.get(), timeout=idle_seconds)
            except asyncio.TimeoutError:
                await _send(websocket, ChatErrorDTO(
                    code='idle_timeout',
                    content='Диалог закрыт из-за неактивности.',
                ))
                return
            if event is None or cancel_event.is_set():
                return
            if event.get('type') != 'websocket.receive' or event.get('text') is None:
                await _send(websocket, ChatErrorDTO(
                    code='invalid_message',
                    content='Не удалось разобрать сообщение.',
                ))
                continue
            raw = event['text']
            if len(raw) > max_chars + _RAW_EXTRA_CHARS:
                await _send(websocket, ChatErrorDTO(
                    code='message_too_large',
                    content='Сообщение слишком длинное.',
                ))
                continue
            try:
                inbound = ChatInboundDTO.model_validate_json(raw)
            except ValidationError:
                await _send(websocket, ChatErrorDTO(
                    code='invalid_message',
                    content='Не удалось разобрать сообщение.',
                ))
                continue
            if not inbound.content.strip():
                await _send(websocket, ChatErrorDTO(
                    code='empty_message',
                    content='Введите непустой ответ.',
                ))
                continue
            if len(inbound.content) > max_chars:
                await _send(websocket, ChatErrorDTO(
                    code='message_too_large',
                    content='Сообщение слишком длинное.',
                ))
                continue
            if state.stage in (ChatStage.COMPLETED, ChatStage.FAILED):
                await _send(websocket, ChatErrorDTO(
                    code='dialogue_finished',
                    content='Диалог уже завершён.',
                ))
                return
            if not await _send(websocket, ChatProcessingDTO()):
                return
            try:
                turn = await asyncio.to_thread(
                    ai_agent_service.process_message,
                    state,
                    inbound.content,
                    cancel_event,
                )
            except Exception:
                logger.exception(f'Chat {session_id} failed while processing a message')
                if not cancel_event.is_set():
                    await _send(websocket, ChatErrorDTO(
                        code='internal',
                        content='Не удалось обработать сообщение.',
                    ))
                return
            if cancel_event.is_set() or turn.type == 'cancelled':
                return
            if not await _send(websocket, _wire(turn)):
                return
            if turn.type == 'message':
                continue
            if turn.type == 'error' and turn.code in _NON_FATAL_ERROR_CODES:
                continue
            return
    finally:
        cancel_event.set()
        reader.cancel()
        try:
            await reader
        except asyncio.CancelledError:
            pass
        except Exception:
            pass
        try:
            await websocket.close()
        except Exception:
            pass
        logger.info(f'Chat {session_id} disconnected')
