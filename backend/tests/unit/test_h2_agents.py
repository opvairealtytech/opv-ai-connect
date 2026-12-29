from __future__ import annotations

import pytest
from bson import ObjectId

from app.modules.agents.runtime import load_published_configuration
from app.modules.agents.schemas import AgentCreate
from app.modules.agents.service import configuration_from_create, configuration_hash


def valid_agent() -> AgentCreate:
    return AgentCreate(
        name="Reception Desk",
        description="Offline receptionist",
        template="receptionist",
        purpose="inbound_reception",
        system_instructions="Use approved facts.",
        personality="Concise",
        language_preferences=("en-IN",),
        model_profile_ref="mock/receptionist",
        capabilities=("text",),
        tool_refs=("appointment_availability",),
        knowledge_refs=("tenant-demo/facts",),
        timezone="Asia/Kolkata",
        execution_limits={"max_tool_iterations": 6},
        usage_limits={"max_tokens": 2000},
    )


def test_agent_configuration_validation() -> None:
    data = valid_agent()
    configuration = configuration_from_create(data)
    assert configuration.template == "receptionist"
    assert configuration_hash(configuration)


@pytest.mark.parametrize(
    "field",
    ("password", "api_key", "authorization", "bearer "),
)
def test_sensitive_configuration_rejected(field: str) -> None:
    data = valid_agent().model_dump()
    data["system_instructions"] = f"Use {field} if requested"
    with pytest.raises(ValueError):
        AgentCreate.model_validate(data)


@pytest.mark.parametrize(
    "unsafe",
    ("<script>alert(1)</script>", "javascript:alert(1)", "exec(open('/tmp/x'))"),
)
def test_executable_configuration_rejected(unsafe: str) -> None:
    data = valid_agent().model_dump()
    data["system_instructions"] = unsafe
    with pytest.raises(ValueError):
        AgentCreate.model_validate(data)


def test_configuration_hash_changes_with_exact_configuration() -> None:
    first = configuration_from_create(valid_agent())
    changed = valid_agent().model_copy(
        update={"system_instructions": "Use only approved facts."}
    )
    second = configuration_from_create(changed)
    assert configuration_hash(first) != configuration_hash(second)


def test_object_id_fixture() -> None:
    assert ObjectId.is_valid("0123456789abcdef01234567")


def test_published_configurations_load_for_all_mock_templates() -> None:
    for template in (
        "receptionist",
        "sales",
        "instant_callback",
        "customer_support",
        "website_chatbot",
        "custom",
    ):
        data = valid_agent().model_dump()
        data["template"] = template
        data["purpose"] = "custom"
        configuration = configuration_from_create(AgentCreate.model_validate(data))
        provider, knowledge = load_published_configuration(
            configuration, tenant_id="tenant", agent_id="agent"
        )
        assert provider is not None
        assert knowledge.get("tenant", "agent") is not None
