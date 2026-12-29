from datetime import UTC, datetime, timedelta, timezone

import pytest
from bson import BSON, ObjectId
from pydantic import ValidationError

from app.modules.audit.models import AuditMetadata
from app.modules.memberships.schemas import MembershipCreate
from app.modules.organizations.schemas import OrganizationCreate
from app.modules.roles.schemas import RoleCreate
from app.modules.users.models import UserDocument
from app.modules.users.schemas import UserCreate, UserResponse


def test_object_id_is_bson_in_storage_and_string_in_json() -> None:
    document = UserDocument(
        email="person@example.org",
        normalized_email="person@example.org",
        full_name="Test User",
    )
    bson_document = document.to_bson()
    json_document = document.model_dump(mode="json", by_alias=True)

    BSON.encode(bson_document)
    assert isinstance(bson_document["_id"], ObjectId)
    assert json_document["_id"] == str(document.id)
    response = UserResponse.from_document(document)
    assert response.model_dump(mode="json")["id"] == str(document.id)


def test_timestamps_are_aware_and_normalized_to_utc() -> None:
    timestamp = datetime(
        2025, 1, 1, 12, tzinfo=timezone(timedelta(hours=5, minutes=30))
    )
    document = UserDocument(
        email="person@example.org",
        normalized_email="person@example.org",
        full_name="Test User",
        created_at=timestamp,
        updated_at=timestamp,
    )
    assert document.created_at == datetime(2025, 1, 1, 6, 30, tzinfo=UTC)

    with pytest.raises(ValidationError):
        UserDocument(
            email="person@example.org",
            normalized_email="person@example.org",
            full_name="Test User",
            created_at=datetime(2025, 1, 1),
        )


@pytest.mark.parametrize(
    "data",
    [
        {"email": "not-an-email", "full_name": "Name"},
        {"email": "person@example.org", "full_name": " "},
        {
            "email": "person@example.org",
            "full_name": "Name",
            "password": "not-accepted",
        },
    ],
)
def test_user_creation_schema_validation(data: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        UserCreate.model_validate(data)


def test_tenant_creation_schemas_do_not_accept_ownership_fields() -> None:
    org_id = ObjectId()
    with pytest.raises(ValidationError):
        OrganizationCreate.model_validate(
            {"name": "Example", "slug": "example", "created_by": str(org_id)}
        )
    with pytest.raises(ValidationError):
        MembershipCreate.model_validate(
            {
                "user_id": str(ObjectId()),
                "role_id": str(ObjectId()),
                "organization_id": str(org_id),
            }
        )
    with pytest.raises(ValidationError):
        RoleCreate.model_validate({"name": "Viewer", "organization_id": str(org_id)})


def test_organization_slug_timezone_and_role_permissions_are_validated() -> None:
    with pytest.raises(ValidationError):
        OrganizationCreate(name="Example", slug="Not a slug")
    with pytest.raises(ValidationError):
        OrganizationCreate(name="Example", slug="example", timezone="Mars/Olympus")
    with pytest.raises(ValidationError):
        RoleCreate(name="Custom", permissions={"*"})


def test_audit_metadata_filters_unapproved_and_sensitive_values() -> None:
    metadata = AuditMetadata.model_validate(
        {
            "source": "api",
            "reason_code": "membership_invited",
            "changed_fields": ["email", "password"],
            "password": "secret-password",
            "otp": "123456",
            "api_key": "secret-api-key",
            "access_token": "secret-token",
            "request_body": {"message": "sensitive body"},
            "unapproved": "private value",
        }
    )
    sanitized = metadata.model_dump(mode="json")
    assert sanitized == {
        "source": "api",
        "result": None,
        "reason_code": "membership_invited",
        "changed_fields": ["email"],
    }
    assert "secret" not in str(sanitized)
    assert "sensitive body" not in str(sanitized)


def test_registration_schema_requires_terms_and_validates_profile() -> None:
    from pydantic import ValidationError

    from app.modules.auth.schemas import RegistrationCreate

    valid = RegistrationCreate(
        email="person@example.org",
        first_name="Alex",
        last_name="Morgan",
        country_code="US",
        company_website="https://example.org",
        terms_accepted=True,
    )
    assert valid.country_code == "US"
    assert valid.marketing_consent is False

    with pytest.raises(ValidationError):
        RegistrationCreate(
            email="person@example.org",
            first_name="Alex",
            last_name="Morgan",
            country_code="USA",
            company_website="https://example.org",
            terms_accepted=True,
        )
    with pytest.raises(ValidationError):
        RegistrationCreate(
            email="person@example.org",
            first_name="Alex",
            last_name="Morgan",
            country_code="US",
            company_website="not-a-url",
            terms_accepted=True,
        )
    with pytest.raises(ValidationError):
        RegistrationCreate(
            email="person@example.org",
            first_name="Alex",
            last_name="Morgan",
            country_code="US",
            company_website="https://example.org",
            terms_accepted=False,
        )


def test_legacy_user_document_defaults_are_backward_compatible() -> None:
    document = UserDocument(
        email="legacy@example.org",
        normalized_email="legacy@example.org",
        full_name="Legacy User",
    )

    assert document.marketing_consent is False
    assert document.terms_accepted_at is None
    assert document.terms_version is None
    assert document.onboarding_status.value == "legacy"
