from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status

from src.api.auth import get_current_user
from src.depends import get_data_service
from src.dto.api_core_dto import BaseResponseDTO
from src.dto.form_dto import FormListResponseDTO, FormResponseDTO, FormUpdateDTO, FormWithFieldsCreateDTO
from src.services.data_service import DataService


form_router = APIRouter(prefix='/forms', tags=['Формы'], dependencies=[Depends(get_current_user)])


@form_router.get('')
def list_forms(service: Annotated[DataService, Depends(get_data_service)]) -> FormListResponseDTO:
    return FormListResponseDTO(route='/forms', success=True, forms=service.list_forms())


@form_router.post('', status_code=status.HTTP_201_CREATED)
def create_form(
    data: FormWithFieldsCreateDTO,
    service: Annotated[DataService, Depends(get_data_service)],
) -> FormResponseDTO:
    form = service.create_form_with_fields(data)
    return FormResponseDTO(route='/forms', success=True, form=form)


@form_router.post('/{form_id}')
def update_form(
    form_id: UUID,
    data: FormUpdateDTO,
    service: Annotated[DataService, Depends(get_data_service)],
) -> FormResponseDTO:
    form = service.update_form(form_id, data)
    return FormResponseDTO(route='/forms/{form_id}', success=True, form=form)


@form_router.delete('/{form_id}')
def delete_form(
    form_id: UUID,
    service: Annotated[DataService, Depends(get_data_service)],
) -> BaseResponseDTO:
    service.delete_form(form_id)
    return BaseResponseDTO(route='/forms/{form_id}', success=True)
