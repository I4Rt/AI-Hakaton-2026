from pydantic import BaseModel, JsonValue

from .api_core_dto import BaseResponseDTO


class ComputerStatusDTO(BaseModel):
    computer_id: str
    status: str


class ComputerListResponseDTO(BaseResponseDTO):
    computers: list[ComputerStatusDTO]


class ComputerInfoResponseDTO(BaseResponseDTO):
    computer_id: str
    available: bool
    info: dict[str, JsonValue] | None
