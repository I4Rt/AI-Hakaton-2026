from fastapi import APIRouter, Depends

from src.api.auth import get_current_user
from src.dto.computer_dto import ComputerInfoResponseDTO, ComputerListResponseDTO


computer_router = APIRouter(prefix='/computers', tags=['ПК'], dependencies=[Depends(get_current_user)])


@computer_router.get('')
def list_computers() -> ComputerListResponseDTO:
    return ComputerListResponseDTO(
        route='/computers', success=True, context='Windows agent is not connected', computers=[],
    )


@computer_router.post('/{computer_id}/info')
def request_computer_info(computer_id: str) -> ComputerInfoResponseDTO:
    return ComputerInfoResponseDTO(
        route='/computers/{computer_id}/info', success=True, context='Windows agent is not connected',
        computer_id=computer_id, available=False, info=None,
    )
