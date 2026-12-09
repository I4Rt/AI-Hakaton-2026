"""Ссылки для прошивки Radxa CM5.

Фронт забирает URL образа и URL установщика агента. Саму плату и сокет
агента этот сервер не трогает: агент слушает только 127.0.0.1:27183.
"""

from fastapi import APIRouter, Depends

from .auth import get_current_user

from src.depends import get_data_service
from src.services.data_service import DataService
from src.dto.user_dto import UserDTO
from src.dto.deploy_dto import DeployLinkResponseDTO


deploy_router = APIRouter(
    prefix='/user/deploy',
    tags=['Прошивка Radxa CM5'],
)


@deploy_router.get(
    '/image',
    response_model=DeployLinkResponseDTO,
)
def get_deploy_image(
    current_user: UserDTO = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service),
):
    link = data_service.get_deploy_image_link(current_user) #will be over id of image
    return DeployLinkResponseDTO(
        route='/user/deploy/image',
        success=True,
        url=link.url,
        filename=link.filename,
        expires_at=link.expires_at,
    )


@deploy_router.get(
    '/agent',
    response_model=DeployLinkResponseDTO,
)
def get_deploy_agent(
    current_user: UserDTO = Depends(get_current_user),
    data_service: DataService = Depends(get_data_service),
):
    link = data_service.get_deploy_agent_link(current_user)
    return DeployLinkResponseDTO(
        route='/user/deploy/agent',
        success=True,
        url=link.url,
        filename=link.filename,
        expires_at=link.expires_at,
    )
