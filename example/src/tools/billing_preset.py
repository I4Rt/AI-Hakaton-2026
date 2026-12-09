from .model_type import ModelType
from .training_mode import TrainingMode


MODEL_BILLING_PRESET = {
    ModelType.YOLOV5_S:   1.0
}

def get_default_model_billing_multiplicator() -> float:
    return MODEL_BILLING_PRESET

TRAIN_MODE_BILLING_PRESET = {
    TrainingMode.QUICK_PROBE:       0.5,
    TrainingMode.FROZEN_BACKBONE:   1.0,
    TrainingMode.FULL_FINETUNE:     2.0,
}

def get_default_train_mode_billing_multiplicator() -> float:
    return TRAIN_MODE_BILLING_PRESET

EPOCH_BILLING_MULTIPLICATOR = 0.3

def get_default_epoch_billing_multuplicator() -> float:
    return EPOCH_BILLING_MULTIPLICATOR

SAMPLES_BILLING_MULTIPLICATOR = 0.05

def get_default_samples_billing_multuplicator() -> float:
    return SAMPLES_BILLING_MULTIPLICATOR

TOKENS_BILLING_MULTIPLICATOR = 100

def get_default_tokens_billing_multuplicator() -> float:
    return TOKENS_BILLING_MULTIPLICATOR
