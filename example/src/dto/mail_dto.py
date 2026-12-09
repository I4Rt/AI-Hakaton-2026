from pydantic import BaseModel, Field

from src.dto.api_core_dto import BaseResponseDTO

from src.tools.mail_status import MailStatus, MailCodeStatus


class MailDTO(BaseModel):
    mail: str


class MailCodeDTO(MailDTO):
    code: str


class MailStatusDTO(BaseModel):
    success: bool
    status:  MailStatus | None = Field(default=None)


class MailCodeAcceptDTO(BaseModel):
    success: bool
    status:  MailCodeStatus | None = Field(default=None)


class MailCodeSetResponseDTO(BaseResponseDTO):
    mail_status: MailStatusDTO | None = Field(default=None)

class MailBodyDTO(BaseModel):
    recipient: str
    mail:      str