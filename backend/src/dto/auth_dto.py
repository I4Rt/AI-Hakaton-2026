from pydantic import BaseModel, SecretStr

from .api_core_dto import BaseResponseDTO


class LoginDTO(BaseModel):
    username: str
    password: SecretStr


class LoginResponseDTO(BaseResponseDTO):
    username: str
