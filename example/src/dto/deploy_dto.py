from datetime import datetime

from pydantic import BaseModel, Field

from .api_core_dto import BaseResponseDTO


class DeployLinkDTO(BaseModel):
    url: str
    filename: str
    expires_at: datetime | None = None


class DeployLinkResponseDTO(BaseResponseDTO):
    """Прямая ссылка, которую фронт передаёт локальному агенту как есть."""

    url: str
    filename: str
    expires_at: datetime | None = Field(default=None)
