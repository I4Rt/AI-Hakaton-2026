"""Служебный API управления обучением (обратная связь для сервиса обучения).

Вызовы «сервис→сервис»: сервис обучения перед каждым следующим этапом
спрашивает шлюз, нужно ли остановить прогон. `last_stage` принимается
для совместимости и на решение не влияет. Токены за этапы не
списываются — обучение оплачивается целиком при запуске.

TODO: закрыть служебной авторизацией (сервис-токен) — сейчас открыто для отладки.
"""
from fastapi import APIRouter, Depends, Query
from fastapi import HTTPException, status
from loguru import logger
from uuid import UUID

from src.depends import get_training_service, get_conversion_service
from src.services.training_service import TrainingService
from src.services.conversion_service import ConversionService
from src.dto.conversion_dto import ConversionResultDTO
from src.dto.api_core_dto import BaseResponseDTO
from src.dto.training_dto import GateAction, TaskGateResponseDTO, TrainingModelResponseDTO
from src.dto.training_gate_dto import TrainingGateRequestDTO
from src.tools.training_status import TrainingStatus

service_router = APIRouter(
    prefix='/service',
    tags=['Управление обучением (служебное)']
)

@service_router.get(
    '/training/tasks/{task_id}',
)
def training_checkout(
    task_id:          UUID,
    training_service: TrainingService  = Depends(get_training_service)
):
    res = training_service.get_task_status(task_id=task_id)

    if res is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task {task_id} not found"
        )
    return res

@service_router.post(
    '/training/tasks/{task_id}/gate',
)
def training_gate(
    task_id:          UUID,
    chunk_data:       TrainingGateRequestDTO,
    training_service: TrainingService  = Depends(get_training_service)
) -> BaseResponseDTO:
    gate_responce = training_service.update_tusk_on_chunk(task_id, chunk_data)
    return BaseResponseDTO(
        route="/training/tasks/{task_id}/gate",
        success=bool(gate_responce)
    )


# @service_router.post(
#     '/training/tasks/{task_id}/stop',
#     response_model = TrainingModelResponseDTO
# )
# def stop_training(
#     model_id:          UUID,
#     training_service: TrainingService = Depends(get_training_service)
# ):
#     ...
#     # TODO


@service_router.get(
    '/converion/tasks/{task_id}/gate',
)
def conversion_gate(
    task_id: UUID,
    conversion_result_dto: ConversionResultDTO,
    conversion_service: ConversionService = Depends(get_conversion_service)
):
    conversion_service.process_conversion_result(conversion_result_dto)
    logger.info(f'Got conversion process status: conversion_id: {conversion_result_dto.conversion_id}, is_healty status: {conversion_result_dto.is_healthy}')
    return TaskGateResponseDTO(
        task_id = task_id,
        status  = TrainingStatus.COMPLETED if conversion_result_dto.is_healthy else TrainingStatus.FAILED,
        balance = 0,
        action  = GateAction.STOP,
    )
