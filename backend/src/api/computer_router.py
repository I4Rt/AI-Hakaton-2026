from typing import Annotated

from fastapi import APIRouter, Depends, Path
from fastapi.responses import Response

from src.api.auth import get_current_user
from src.depends import get_device_service
from src.dto.computer_dto import ComputerListResponseDTO
from src.services.device_service import DeviceService


computer_router = APIRouter(prefix='/computers', tags=['ПК'], dependencies=[Depends(get_current_user)])


@computer_router.get('')
def list_computers() -> ComputerListResponseDTO:
    return ComputerListResponseDTO(
        route='/computers', success=True, context='Windows agent is not connected', computers=[],
    )


@computer_router.post(
    '/{computer_id}/info',
    response_class=Response,
    responses={200: {'content': {'application/json': {}}}},
)
def request_computer_info(
    computer_id: Annotated[str, Path(pattern=r'^[0-9]{1,10}$')],
    device_service: DeviceService = Depends(get_device_service),
) -> Response:
    return Response(content=device_service.get_info(int(computer_id)), media_type='application/json')
