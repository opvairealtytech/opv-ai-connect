from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.people.schemas import ContactFields, ContactUpdate, LeadCreate, LeadUpdate


def test_contact_identity_normalization() -> None:
    contact = ContactFields(display_name=" Customer ", email=" PERSON@example.org ")
    assert contact.display_name == "Customer"
    assert contact.email == "person@example.org"
    assert contact.phone_number is None
    phone = ContactFields(display_name="Person", phone_number="+14155552671")
    assert phone.phone_number == "+14155552671"
    with pytest.raises(ValidationError):
        ContactFields.model_validate({"display_name": "No identity"})
    with pytest.raises(ValidationError):
        ContactFields(display_name="Customer", phone_number="12345678")
    with pytest.raises(ValidationError):
        ContactFields.model_validate(
            {
                "display_name": "Customer",
                "email": "person@example.org",
                "outreach_status": "allowed",
            }
        )
    with pytest.raises(ValidationError):
        ContactUpdate.model_validate(
            {"display_name": "Customer", "email": "person@example.org", "revision": "1"}
        )


def test_lead_input_rejects_contact_reassignment_and_invalid_stage() -> None:
    contact_id = uuid4()
    assert LeadCreate(contact_id=contact_id, title="Enquiry").stage == "new"
    with pytest.raises(ValidationError):
        LeadUpdate.model_validate(
            {"title": "Enquiry", "revision": 1, "contact_id": str(contact_id)}
        )
    with pytest.raises(ValidationError):
        LeadCreate.model_validate(
            {"contact_id": str(contact_id), "title": "Enquiry", "stage": "invalid"}
        )
