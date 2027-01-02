"""Fast validation checks for the workspace creation contract."""

import pytest
from pydantic import ValidationError

from app.organizations.schemas import OrganizationCreate


def test_workspace_name_is_trimmed() -> None:
    assert OrganizationCreate(name="  OPV Realty  ").name == "OPV Realty"


@pytest.mark.parametrize(
    "payload",
    [
        {"name": ""},
        {"name": "   "},
        {"name": "a" * 121},
        {"name": "a\nb"},
        {"name": "Workspace", "role": "owner"},
        {"name": "Workspace", "organization_id": "another-tenant"},
        {"name": "Workspace", "created_by": "another-user"},
    ],
)
def test_invalid_workspace_payload(payload: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        OrganizationCreate.model_validate(payload)
