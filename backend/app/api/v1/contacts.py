"""Contact endpoints nested under companies and direct contact updates."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.company import ContactCreate, ContactRead, ContactUpdate
from app.services import companies as company_service
from app.services import contacts as contact_service

router = APIRouter(tags=["contacts"])


@router.get("/companies/{company_id}/contacts", response_model=list[ContactRead])
def list_company_contacts(
    company_id: int,
    session: Session = Depends(get_db),
) -> list[ContactRead]:
    company = company_service.get_company_detail(session, company_id)
    return [ContactRead.model_validate(contact) for contact in company.contacts]


@router.post(
    "/companies/{company_id}/contacts",
    response_model=ContactRead,
    status_code=status.HTTP_201_CREATED,
)
def add_company_contact(
    company_id: int,
    payload: ContactCreate,
    session: Session = Depends(get_db),
) -> ContactRead:
    company = company_service.get_company_detail(session, company_id)
    contact = contact_service.add_contact(session, company, payload)
    return ContactRead.model_validate(contact)


@router.patch("/contacts/{contact_id}", response_model=ContactRead)
def update_contact(
    contact_id: int,
    payload: ContactUpdate,
    session: Session = Depends(get_db),
) -> ContactRead:
    contact = contact_service.get_contact(session, contact_id)
    updated = contact_service.update_contact(session, contact, payload)
    return ContactRead.model_validate(updated)


@router.delete(
    "/contacts/{contact_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def delete_contact(
    contact_id: int,
    session: Session = Depends(get_db),
) -> Response:
    contact = contact_service.get_contact(session, contact_id)
    contact_service.delete_contact(session, contact)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
