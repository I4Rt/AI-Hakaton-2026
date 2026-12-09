from pydantic import BaseModel, Field
from typing import Optional

from .api_core_dto import BaseResponseDTO
from src.tools.training_mode import TrainingMode
from src.tools.model_type import ModelType

class TrainingBillingCoefficients(BaseModel):
    model_multiplier:float
    mode_multiplier:float
    sample_multiplier:float
    tokens_multiplier:float

class ModeMultiplier(BaseModel):
    mode: TrainingMode
    multiplier: float

class ModelMultipler(BaseModel):
    model: ModelType
    multiplier: float

class TokenBillingDTO(BaseModel):
    bill: int

class BillingResultDTO(TokenBillingDTO):
    balance: int
    success: bool

class TokenBillingResponseDTO(BaseResponseDTO):
    billing: TokenBillingDTO

class TrainingTokensBillingUpdateDTO(BaseModel):
    model_multiplier:  Optional[dict [ModelType,    float]] = None
    mode_multiplier:   Optional[dict [TrainingMode, float]] = None
    sample_multiplier: Optional[float                     ] = None
    tokens_multiplier: Optional[float                     ] = None
    epoch_multiplier:  Optional[float                     ] = None

class TrainingTokensBillingDTO(BaseModel):
    model_multiplier:  dict [ModelType,    float]
    mode_multiplier:   dict [TrainingMode, float]
    sample_multiplier: float                     
    tokens_multiplier: float   
    epoch_multiplier:  float 

class TrainingTokensResponceDTO(BaseResponseDTO):
    pricing: TrainingTokensBillingDTO