"""Starter configurations, not separate engines or simulated integrations."""

from app.agents.schemas import (
    AgentDraft,
    AgentTemplate,
    AppointmentConfig,
    CallbackConfig,
    CustomerSupportConfig,
    FollowupConfig,
    OutboundSalesConfig,
    ReceptionistConfig,
    TemplateResponse,
    WebsiteAssistantConfig,
    WorkflowConfig,
)

_TEMPLATE_DATA: dict[AgentTemplate, tuple[str, str, str]] = {
    "receptionist": (
        "Receptionist",
        "Handle enquiries and direct visitors to the right person.",
        "Welcome visitors, understand their enquiry and provide verified business "
        "information. Do not claim that an appointment is booked.",
    ),
    "sales": (
        "Sales agent",
        "Explain products and qualify interested customers.",
        "Understand the customer's needs, explain verified products and services, "
        "and ask relevant qualification questions. Never invent prices or offers.",
    ),
    "customer_support": (
        "Customer support",
        "Help customers resolve questions and problems.",
        "Listen carefully, explain verified policies and offer practical next steps. "
        "Do not claim a refund, ticket or resolution has been processed.",
    ),
    "appointment": (
        "Appointment assistant",
        "Collect booking preferences and help schedule appointments.",
        "Ask for preferred dates, times and service details. "
        "Confirm details clearly and never claim a booking is finalized.",
    ),
    "instant_callback": (
        "Instant Lead Callback",
        "Automatically contact new business enquiries and understand "
        "customer requirements.",
        "Contact new enquiries promptly, understand requirements, classify interest, "
        "and record follow-up or appointment requests.",
    ),
    "followup": (
        "Follow-up assistant",
        "Follow up with customers who have already shown interest.",
        "Reach out to interested leads on schedule, understand updated interest, "
        "and stop immediately on opt-out or completion.",
    ),
    "website_chatbot": (
        "Website assistant",
        "Answer website visitor questions.",
        "Help visitors find verified information in concise language. "
        "Ask clarification when necessary and acknowledge unknown answers.",
    ),
    "custom": (
        "Custom agent",
        "Define an assistant for your business.",
        "Follow the owner's authorized business instructions. "
        "Ask for clarification and avoid inventing facts.",
    ),
}


def _default_workflow(template: AgentTemplate) -> WorkflowConfig:
    if template == "instant_callback":
        return WorkflowConfig(
            business_objective=(
                "Contact new enquiries and qualify customer requirements."
            ),
            trigger="enquiry.received",
            input_sources=["website_form", "api"],
            permitted_actions=[
                "read_authorized_knowledge",
                "find_customer",
                "create_or_update_lead",
                "request_human_callback",
                "request_appointment",
            ],
            escalation_rules=(
                "Escalate to human team when requested or when pricing "
                "approval is needed."
            ),
            output_requirements=(
                "Record requirements, interest classification, and next action."
            ),
            success_criteria="Customer contacted and outcome recorded.",
        )
    if template == "sales":
        return WorkflowConfig(
            business_objective=(
                "Contact approved customer lists and identify interested buyers."
            ),
            trigger="campaign.scheduled",
            input_sources=["customer_list"],
            permitted_actions=[
                "read_authorized_knowledge",
                "find_customer",
                "create_or_update_lead",
                "request_human_callback",
                "schedule_followup",
            ],
            outbound_sales=OutboundSalesConfig(
                qualification_questions=[
                    "What is your timeline?",
                    "What is your budget range?",
                ],
                handover_rules="Hand over qualified buyers to sales team.",
            ),
        )
    if template == "receptionist":
        return WorkflowConfig(
            business_objective="Answer incoming business calls and route enquiries.",
            trigger="call.incoming",
            input_sources=["business_phone"],
            permitted_actions=[
                "read_authorized_knowledge",
                "find_customer",
                "create_or_update_lead",
                "request_human_callback",
                "request_authorized_agent_handover",
            ],
            receptionist=ReceptionistConfig(
                departments=["Sales", "Support", "Billing"],
                transfer_rules=(
                    "Transfer to requested department or take a callback request."
                ),
            ),
        )
    if template == "customer_support":
        return WorkflowConfig(
            business_objective="Answer customer questions and resolve common issues.",
            trigger="support.message",
            input_sources=["whatsapp", "email", "website_chat"],
            permitted_actions=[
                "read_authorized_knowledge",
                "find_customer",
                "request_human_callback",
            ],
            customer_support=CustomerSupportConfig(
                common_issues=["Order status", "Pricing", "Account help"],
                allowed_support_actions=["Answer from verified knowledge"],
                escalation_conditions="Escalate billing disputes or unresolved issues.",
                responsible_team="Customer Support",
            ),
        )
    if template == "appointment":
        return WorkflowConfig(
            business_objective="Check availability and coordinate customer bookings.",
            trigger="appointment.requested",
            input_sources=["website_form", "whatsapp", "phone"],
            permitted_actions=[
                "read_authorized_knowledge",
                "find_customer",
                "request_appointment",
            ],
            appointment=AppointmentConfig(
                services=["Consultation"],
                working_days=["Mon", "Tue", "Wed", "Thu", "Fri"],
                booking_rules=(
                    "Collect preferred slot; do not confirm without calendar sync."
                ),
            ),
        )
    if template == "followup":
        return WorkflowConfig(
            business_objective=(
                "Follow up with interested leads and update lead status."
            ),
            trigger="followup.required",
            input_sources=["qualified_leads"],
            permitted_actions=[
                "read_authorized_knowledge",
                "find_customer",
                "create_or_update_lead",
                "schedule_followup",
                "request_human_callback",
            ],
            followup=FollowupConfig(
                lead_stages=["contacted", "qualified"],
                followup_channels=["whatsapp", "email"],
            ),
        )
    if template == "website_chatbot":
        return WorkflowConfig(
            business_objective=(
                "Answer website visitors and collect business enquiries."
            ),
            trigger="website.visitor_message",
            input_sources=["website_widget"],
            permitted_actions=[
                "read_authorized_knowledge",
                "find_customer",
                "create_or_update_lead",
                "request_human_callback",
            ],
            website_chatbot=WebsiteAssistantConfig(
                info_to_collect=["Name", "Email", "Phone", "Requirement"],
            ),
        )
    return WorkflowConfig(
        business_objective="Assist customers according to workspace instructions.",
        trigger="manual",
        permitted_actions=["read_authorized_knowledge", "find_customer"],
    )


def template_draft(template: AgentTemplate, name: str) -> AgentDraft:
    _, description, instructions = _TEMPLATE_DATA[template]
    callback_config = (
        CallbackConfig(
            objectives=[
                "Understand customer requirements",
                "Identify interested customers",
                "Arrange human callbacks",
            ],
            lead_sources=["website_form"],
        )
        if template == "instant_callback"
        else None
    )
    return AgentDraft(
        name=name,
        template=template,
        description=description,
        greeting="Hello! How can I help you today?",
        instructions=instructions,
        personality="Professional, helpful and concise.",
        languages=["en-IN"],
        desired_channels=["phone"] if template == "instant_callback" else [],
        callback_config=callback_config,
        workflow_config=_default_workflow(template),
    )


def list_templates() -> list[TemplateResponse]:
    return [
        TemplateResponse(
            id=key,
            name=value[0],
            description=value[1],
            draft=template_draft(key, value[0]),
        )
        for key, value in _TEMPLATE_DATA.items()
    ]
