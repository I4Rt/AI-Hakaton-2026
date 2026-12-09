from datetime import datetime

from pydantic import BaseModel, ConfigDict, JsonValue


class SystemSettingDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str
    value: JsonValue
    updated_at: datetime
