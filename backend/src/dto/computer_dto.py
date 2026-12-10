from pydantic import BaseModel

from .api_core_dto import BaseResponseDTO


class ComputerStatusDTO(BaseModel):
    computer_id: str
    status: str


class ComputerListResponseDTO(BaseResponseDTO):
    computers: list[ComputerStatusDTO]
