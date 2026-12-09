from pydantic import BaseModel, Field

class BaseResponseDTO(BaseModel):
    route:str
    success:bool
    context:str = Field(default='')