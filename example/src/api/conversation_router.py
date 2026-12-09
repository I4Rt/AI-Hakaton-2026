from fastapi import APIRouter, Depends, status
from loguru import logger
from uuid import UUID

from .auth import get_current_user


from src.depends import get_data_service, get_conversion_service
from src.services.data_service import DataService
from src.services.conversion_service import ConversionService
from src.dto.conversion_dto import *
from src.dto.api_core_dto import BaseResponseDTO
from src.dto.user_dto import UserDTO

conversion_router = APIRouter(
    prefix='/conversion',
)


@conversion_router.post(
    ''
)
def add_conversation_task(
    dataset_id:         UUID,
    model_id:           UUID,
    start_dto:          ConversionStartDTO,
    current_user:       UserDTO             = Depends(get_current_user),
    conversion_service: ConversionService   = Depends(get_conversion_service),
):
    try:
        conversion_dto = conversion_service.create_conversation_task(
            model_id     = model_id,
            current_user = current_user,
            start_dto    = start_dto,
        )  
        logger.info(f'Conversion task with for model {conversion_dto.model_type} with id {model_id} was created on id {conversion_dto.id}')
        return ConversationModelResponseDTO(
            route   = '/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model/{model_id}/conversion',
            success = True,
            model   = conversion_dto,
        )
    except conversion_service.ServiceException as e:
        logger.info(f'Can not create conversion task for model with id {model_id} because of {e}')
        return ConversationModelResponseDTO(
            route   = '/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model',
            success = False,
            context = f'{e}',
            model   = None,
        )

@conversion_router.get(
    '/{conversion_id}'
)
def get_conversion(
    conversion_id:     UUID,
    conversion_serive: ConversionService = Depends(get_conversion_service)
) -> ConversionResponceDTO:
    try:
        conversion_dto = conversion_serive.get_conversion(
            conversion_id=conversion_id
        )
        return ConversionResponceDTO(
            route = '/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model/{model_id}/conversion/{conversion_id}',
            success = True,
            conversion = conversion_dto
        )
    except Exception as e:
        return ConversionResponceDTO(
            route = '/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model/{model_id}/conversion/{conversion_id}',
            success = False,
            context = f"Get conversion by id exception: {e}",
            conversion = None
        )

@conversion_router.get(
    '/'
)
def get_conversion_list_by_model(
    model_id,
    conversion_service: ConversionService = Depends(get_conversion_service),
) -> ConversionListResponceDTO:
    try:
        conversion_list = conversion_service.get_conversion_list_by_model(
            model_id
        )
        return ConversionListResponceDTO(
            route = '/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model/{model_id}/conversion',
            success = True,
            conversion_list = conversion_list
        )
    except Exception as e:
        return ConversionListResponceDTO(
            route = '/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model/{model_id}/conversion',
            success = False,
            context = f"Get conversion list by model id exception: {e}",
            conversion_list = None
        )


@conversion_router.delete(
    '/{conversion_id}'
)
def delete_conversion(
    conversion_id:     UUID,
    conversion_serive: ConversionService = Depends(get_conversion_service)
) -> BaseResponseDTO:
    
    success_status = False
    context = ''
    try:
        success_status = conversion_serive.delete_conversion(conversion_id=conversion_id)
    except Exception as e:
        context = f"Delete conversion by id exception: {e}",
    return ConversionResponceDTO(
        route = '/user/{user_id}/project/{project_id}/dataset/{dataset_id}/model/{model_id}/conversion/{conversion_id}',
        success = success_status,
        context = context
    )

# TODO: conversion list over dataset
# TODO: WS user_conversation_status_list


