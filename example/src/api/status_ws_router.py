"""WebSocket о состоянии обучения: баланс токенов + статусы моделей.

Путь: ws://<host>/user/status

Аутентификация handshake — одним из двух способов:
- `?ticket=` — одноразовый ticket с `GET /user/ws-ticket` (для браузера:
  `WebSocket` не умеет ставить заголовок Authorization);
- заголовок `Authorization: Basic ...` — для клиентов, которые заголовок
  выставить могут.

Пользователь берётся из ticket или Basic, не из произвольного id в query:
клиент видит только свой баланс и свои задачи. Сервер периодически шлёт снимок
`UserTrainingStatusDTO`:
- `balance` — текущий баланс токенов пользователя;
- `tasks`   — список задач с актуальным статусом; пустой список, если задач нет.
"""
import asyncio
import base64
import binascii
from uuid import UUID

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from loguru import logger

from src.depends import get_training_service, get_data_service
from src.services.training_service import TrainingService
from src.services.data_service import DataService

status_ws_router = APIRouter()

PUSH_INTERVAL_SEC = 2.0  # период отправки снимка состояния


def _user_id_from_basic(websocket: WebSocket, data_service: DataService) -> UUID | None:
    """HTTP Basic из заголовка handshake. None — заголовка нет или пара неверная."""
    header = websocket.headers.get('authorization')
    if not header or not header.lower().startswith('basic '):
        return None

    try:
        decoded = base64.b64decode(header.split(' ', 1)[1]).decode('utf-8')
        login, _, password = decoded.partition(':')
    except (binascii.Error, UnicodeDecodeError, IndexError):
        return None

    if not login:
        return None

    try:
        return data_service.authenticate_user(login, password).id
    except DataService.AuthenticationException:
        return None


def _authenticate_ws(websocket: WebSocket, data_service: DataService) -> UUID | None:
    """Пользователь handshake. None — отказ (соединение закроют кодом 1008).

    Если в query есть `ticket`, проверяется только он: неверный ticket не
    откатывается на Basic. Без параметра остаётся заголовок Authorization.
    """
    if 'ticket' in websocket.query_params:
        return data_service.consume_ws_ticket(
            websocket.query_params.get('ticket', '').strip()
        )
    return _user_id_from_basic(websocket, data_service)


@status_ws_router.websocket('/user/status')
async def user_status_ws(
    websocket:        WebSocket,
    data_service:     DataService     = Depends(get_data_service),
    training_service: TrainingService = Depends(get_training_service),
):
    user_id = _authenticate_ws(websocket, data_service)
    if user_id is None:
        # 1008 — Policy Violation: не пройдена аутентификация.
        await websocket.close(code=1008)
        logger.info('WS /user/status rejected: bad credentials')
        return

    await websocket.accept()
    logger.info(f'WS /user/status connected: user={user_id}')
    try:
        while True:
            status = training_service.get_user_status(user_id)
            await websocket.send_text(status.model_dump_json())
            await asyncio.sleep(PUSH_INTERVAL_SEC)
    except WebSocketDisconnect:
        logger.info(f'WS /user/status disconnected: user={user_id}')
    except Exception as e:
        logger.warning(f'WS /user/status error for user={user_id}: {e}')
        try:
            await websocket.close()
        except Exception:
            pass
