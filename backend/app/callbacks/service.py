"""Enquiry ingestion, contact/lead creation, and callback readiness."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any
from uuid import uuid4

from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError

from app.agents.repository import AgentRepository
from app.callbacks.repository import CallbacksRepository
from app.callbacks.schemas import (
    CallbackDashboardCounts,
    CallbackDashboardResponse,
    CallbackTaskResponse,
    EnquiryIngestRequest,
    EnquiryIngestResponse,
)
from app.database import MongoDatabase, utc_now
from app.organizations.service import OrganizationContext


def _task_response(row: dict[str, Any]) -> CallbackTaskResponse:
    return CallbackTaskResponse.model_validate({**row, "id": row["_id"]})


class CallbacksService:
    def __init__(
        self,
        database: MongoDatabase,
        repo: CallbacksRepository,
        agent_repo: AgentRepository,
    ) -> None:
        self.database = database
        self.repo = repo
        self.agent_repo = agent_repo

    @staticmethod
    def _require_write(context: OrganizationContext) -> None:
        if context.role not in ("owner", "admin"):
            raise HTTPException(
                403, "Enquiry ingestion permission requires owner or admin role."
            )

    async def ingest_enquiry(
        self,
        context: OrganizationContext,
        payload: EnquiryIngestRequest,
        *,
        enforce_role: bool = True,
    ) -> EnquiryIngestResponse:
        if enforce_role:
            self._require_write(context)

        if payload.agent_id is not None:
            agent = await self.agent_repo.get(context, payload.agent_id)
            if agent is None:
                raise HTTPException(404, "Assigned AI employee not found.")

        canonical = json.dumps(
            payload.model_dump(mode="json"),
            sort_keys=True,
            separators=(",", ":"),
        )
        payload_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

        existing = await self.repo.find_enquiry_by_event(
            context.organization_id, payload.event_id
        )
        if existing is not None:
            if existing["payload_hash"] != payload_hash:
                raise HTTPException(
                    409, "Event ID was already used for a different enquiry."
                )
            task = await self.repo.get_task(context, str(existing["callback_task_id"]))
            return EnquiryIngestResponse(
                duplicate=True,
                enquiry_id=str(existing["_id"]),
                contact_id=str(existing["contact_id"]),
                lead_id=str(existing["lead_id"]),
                callback_task_id=str(existing["callback_task_id"]),
                lifecycle_status=task["lifecycle_status"] if task else "blocked",
                blocked_reason=task.get("blocked_reason") if task else None,
            )

        now = utc_now().replace(microsecond=0)
        enquiry_id = str(uuid4())
        lead_id = str(uuid4())
        task_id = str(uuid4())
        source_label = payload.source.replace("_", " ").title()
        lead_title = f"{source_label} enquiry — {payload.display_name}"

        # Unverified contacts and missing telephony integration must remain blocked.
        lifecycle_status = "blocked"
        blocked_reason = (
            "Telephony integration is not connected and contact outreach "
            "consent is unverified."
        )
        next_action = "await_telephony_connection"

        async with self.database.transaction() as tx:
            contact = await self.repo.find_contact_by_identity(
                context.organization_id,
                email=payload.email,
                phone_number=payload.phone_number,
                session=tx,
            )
            if contact is None:
                contact_id = str(uuid4())
                contact_payload = {
                    "display_name": payload.display_name,
                    "email": payload.email,
                    "phone_number": payload.phone_number,
                    "company": payload.company,
                }
                c_fp = hashlib.sha256(
                    json.dumps(contact_payload, sort_keys=True).encode("utf-8")
                ).hexdigest()
                contact = {
                    "_id": contact_id,
                    "organization_id": context.organization_id,
                    "created_by": context.actor_user_id,
                    "creation_key": f"enq:{enquiry_id}",
                    "creation_fingerprint": c_fp,
                    "display_name": payload.display_name,
                    "email": payload.email,
                    "phone_number": payload.phone_number,
                    "company": payload.company,
                    "outreach_status": "unverified",
                    "revision": 1,
                    "created_at": now,
                    "updated_at": now,
                }
                await self.repo.contacts.insert_one(contact, session=tx)
            else:
                contact_id = str(contact["_id"])

            lead_payload = {
                "contact_id": contact_id,
                "title": lead_title[:160],
                "stage": "new",
                "notes": (f"Source: {payload.source}\n{payload.notes}".strip())[:2000],
            }
            l_fp = hashlib.sha256(
                json.dumps(lead_payload, sort_keys=True).encode("utf-8")
            ).hexdigest()
            lead_doc = {
                "_id": lead_id,
                "organization_id": context.organization_id,
                "created_by": context.actor_user_id,
                "creation_key": f"enq:{enquiry_id}",
                "creation_fingerprint": l_fp,
                "contact_id": contact_id,
                "title": lead_payload["title"],
                "stage": "new",
                "notes": lead_payload["notes"],
                "revision": 1,
                "created_at": now,
                "updated_at": now,
            }
            await self.repo.leads.insert_one(lead_doc, session=tx)

            task_doc = {
                "_id": task_id,
                "organization_id": context.organization_id,
                "enquiry_id": enquiry_id,
                "contact_id": contact_id,
                "lead_id": lead_id,
                "agent_id": payload.agent_id,
                "source": payload.source,
                "customer_name": str(contact["display_name"]),
                "customer_email": contact.get("email"),
                "customer_phone": contact.get("phone_number"),
                "lead_title": str(lead_doc["title"]),
                "lead_stage": "new",
                "outreach_status": "unverified",
                "lifecycle_status": lifecycle_status,
                "blocked_reason": blocked_reason,
                "technical_call_status": "not_initiated",
                "customer_interest": "unknown",
                "lead_qualification": "pending",
                "required_next_action": next_action,
                "outcome": None,
                "attempt_count": 0,
                "created_at": now,
                "updated_at": now,
            }
            await self.repo.insert_task(task_doc, session=tx)

            enquiry_doc = {
                "_id": enquiry_id,
                "organization_id": context.organization_id,
                "event_id": payload.event_id,
                "source": payload.source,
                "contact_id": contact_id,
                "lead_id": lead_id,
                "callback_task_id": task_id,
                "payload_hash": payload_hash,
                "created_at": now,
            }
            try:
                await self.repo.insert_enquiry(enquiry_doc, session=tx)
            except DuplicateKeyError as exc:
                raise HTTPException(409, "Duplicate enquiry event detected.") from exc

        return EnquiryIngestResponse(
            duplicate=False,
            enquiry_id=enquiry_id,
            contact_id=contact_id,
            lead_id=lead_id,
            callback_task_id=task_id,
            lifecycle_status=lifecycle_status,
            blocked_reason=blocked_reason,
        )

    async def dashboard(
        self,
        context: OrganizationContext,
        *,
        source: str | None = None,
        lifecycle_status: str | None = None,
        next_action: str | None = None,
        lead_stage: str | None = None,
        q: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> CallbackDashboardResponse:
        all_rows = await self.repo.count_all_tasks(context)
        filtered = await self.repo.list_tasks(
            context,
            source=source,
            lifecycle_status=lifecycle_status,
            next_action=next_action,
            lead_stage=lead_stage,
            q=q,
            date_from=date_from,
            date_to=date_to,
        )
        counts = CallbackDashboardCounts(
            enquiries_received=len(all_rows),
            eligible_tasks=sum(
                1
                for r in all_rows
                if r["lifecycle_status"]
                in ("waiting_for_eligible_callback", "scheduled")
            ),
            waiting_for_connection=sum(
                1 for r in all_rows if r["lifecycle_status"] == "blocked"
            ),
            customers_contacted=sum(
                1 for r in all_rows if int(r.get("attempt_count", 0)) > 0
            ),
            interested_customers=sum(
                1 for r in all_rows if r.get("customer_interest") == "interested"
            ),
            follow_ups_required=sum(
                1 for r in all_rows if r["lifecycle_status"] == "follow_up_required"
            ),
            human_callbacks_requested=sum(
                1
                for r in all_rows
                if r["lifecycle_status"] == "human_callback_requested"
            ),
            appointment_requests=sum(
                1
                for r in all_rows
                if (r.get("outcome") or {}).get("appointment_requested") is True
            ),
            failed_callbacks=sum(
                1 for r in all_rows if r["lifecycle_status"] == "failed"
            ),
        )
        return CallbackDashboardResponse(
            counts=counts,
            items=[_task_response(r) for r in filtered],
        )

    async def get_task(
        self, context: OrganizationContext, task_id: str
    ) -> CallbackTaskResponse:
        row = await self.repo.get_task(context, task_id)
        if row is None:
            raise HTTPException(404, "Callback task not found.")
        return _task_response(row)
