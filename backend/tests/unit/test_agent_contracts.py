"""Agent input and template checks; no provider credentials required."""

import pytest
from pydantic import ValidationError

from app.agents.schemas import AgentCreate, AgentDraft, AgentUpdate, RevisionRequest
from app.agents.templates import list_templates, template_draft


def test_templates_return_independent_configurations() -> None:
    templates = list_templates()
    assert len(templates) == 8
    assert len({template.id for template in templates}) == 8
    first = template_draft("sales", "Sales A")
    second = template_draft("sales", "Sales B")
    first.languages.append("te-IN")
    assert second.languages == ["en-IN"]
    assert first.name != second.name


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "   ", "template": "sales"},
        {"name": "A\nB", "template": "sales"},
        {"name": "X" * 121, "template": "sales"},
        {"name": "A", "template": "unrecognized"},
        {"name": "A", "template": "sales", "organization_id": "forged"},
        {"name": "A", "template": "sales", "api_key": "not-allowed"},
        {"name": "A", "template": "sales", "role": "owner"},
    ],
)
def test_create_rejects_invalid_or_unexpected_fields(payload: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        AgentCreate.model_validate(payload)


@pytest.mark.parametrize("languages", [[], ["bad value"], ["en-IN", "en-IN"]])
def test_draft_language_validation(languages: list[str]) -> None:
    draft = template_draft("custom", "Test").model_dump()
    draft["languages"] = languages
    with pytest.raises(ValidationError):
        AgentDraft.model_validate(draft)


def test_agent_update_requires_revision() -> None:
    with pytest.raises(ValidationError):
        AgentUpdate.model_validate(
            {"draft": template_draft("sales", "Test").model_dump()}
        )
    with pytest.raises(ValidationError):
        RevisionRequest.model_validate({"revision": True})
