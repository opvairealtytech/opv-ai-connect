"""Internal, authenticated published-agent simulations. No HTTP entry point."""

import asyncio
import logging
import secrets
from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType

from bson import ObjectId
from pydantic import SecretStr

from app.core.config import Settings
from app.db.migration_v9 import runtime_v9_state
from app.db.repository import Database
from app.modules.agents.models import AgentVersionDocument
from app.modules.agents.repository import AgentRepository
from app.modules.agents.service import configuration_hash
from app.modules.agents.simulation import SimulationPolicy, compile_simulation
from app.modules.auth.authorization import resolve_organization_principal
from app.modules.auth.service import AuthService
from app.modules.conversations.engine import ConversationEngine
from app.modules.conversations.models import (
    CancellationError,
    ConversationSession,
    ConversationStatus,
    EngineError,
    ModelResponse,
    ToolConfirmation,
)
from app.modules.conversations.tools import ToolPolicyError
from app.modules.knowledge.embeddings import DeterministicOfflineEmbedding
from app.modules.knowledge.mongo_repository import MongoKnowledgeRepository
from app.modules.knowledge.runtime import PinnedKnowledgeRetriever


class RuntimeUnavailable(EngineError):
    def __init__(self) -> None:
        super().__init__("Published simulation unavailable")


@dataclass(frozen=True)
class VersionPin:
    organization_id: ObjectId
    agent_id: ObjectId
    version_id: ObjectId
    ordinal: int
    configuration_hash: str


class PublishedConversation:
    """Own one H1 engine and session. No caller-supplied session or tenant on turns."""

    def __init__(
        self,
        pin: VersionPin,
        engine: ConversationEngine,
        authorize: Callable[[], Awaitable[None]],
        turns: int,
    ) -> None:
        self._pin = pin
        self._engine = engine
        self._authorize = authorize
        self._remaining = turns
        self._session = ConversationSession(
            str(pin.organization_id), str(pin.agent_id), secrets.token_hex(16)
        )
        self._busy = False

    @property
    def pin(self) -> VersionPin:
        return self._pin

    @property
    def session_id(self) -> str:
        return self._session.session_id

    def _check(self) -> None:
        if (
            self._busy
            or self._remaining <= 0
            or self._session.status != ConversationStatus.ACTIVE
        ):
            raise RuntimeUnavailable()

    def _close(self) -> None:
        self._session.cancelled = True
        self._session.status = ConversationStatus.CLOSED
        self._session.messages.clear()
        self._session.context.clear()
        self._session._confirmations.clear()

    async def confirm_tool(
        self, name: str, arguments: Mapping[str, object], operation: str
    ) -> ToolConfirmation:
        """For trusted orchestration only, following explicit human approval."""
        self._check()
        try:
            async with asyncio.timeout(self._engine.config.turn_timeout_seconds):
                await self._authorize()
            self._check()
            return self._engine.confirm_tool(self._session, name, arguments, operation)
        except ToolPolicyError:
            raise ToolPolicyError("Tool confirmation rejected") from None
        except Exception:
            self._close()
            raise RuntimeUnavailable() from None

    async def turn(
        self,
        text: str,
        *,
        confirmed_tool_calls: Collection[ToolConfirmation] = (),
        cancel_event: asyncio.Event | None = None,
    ) -> ModelResponse:
        self._check()
        if not text.strip() or len(text) > self._engine.config.max_context_chars:
            raise EngineError("Invalid turn input")
        self._busy = True
        self._remaining -= 1
        try:
            result = await self._run(text, confirmed_tool_calls, cancel_event)
            self._session.messages[:] = self._engine.bounded_context(self._session)
            return result
        except (asyncio.CancelledError, CancellationError):
            self._close()
            raise
        except ToolPolicyError:
            raise ToolPolicyError("Tool request denied") from None
        except EngineError as exc:
            self._close()
            if str(exc) == "Turn execution timed out":
                raise EngineError("Turn execution timed out") from None
            raise RuntimeUnavailable() from None
        except Exception:
            self._close()
            raise RuntimeUnavailable() from None
        finally:
            self._busy = False

    async def _run(
        self,
        text: str,
        confirmed: Collection[ToolConfirmation],
        event: asyncio.Event | None,
    ) -> ModelResponse:
        turn = self._engine.turn(
            self._session, text, confirmed_tool_calls=confirmed, cancel_event=event
        )
        if event is None:
            return await turn
        task = asyncio.create_task(turn)
        cancel = asyncio.create_task(event.wait())
        try:
            await asyncio.wait((task, cancel), return_when=asyncio.FIRST_COMPLETED)
            if event.is_set():
                raise CancellationError("Conversation cancelled")
            return await task
        finally:
            task.cancel()
            cancel.cancel()
            await asyncio.gather(task, cancel, return_exceptions=True)


class PublishedAgentLoader:
    def __init__(
        self,
        database: Database,
        settings: Settings,
        policies: Mapping[tuple[ObjectId, ObjectId], SimulationPolicy],
    ) -> None:
        if (
            settings.environment not in {"testing", "development"}
            or not settings.auth_enabled
        ):
            raise RuntimeUnavailable()
        self._db = database
        self._auth = AuthService(
            database,
            settings,
            email_provider=None,
            sms_provider=None,
            logger=logging.getLogger(__name__),
        )
        self._agents = AgentRepository(database)
        self._policies = policies

    async def _resolve(
        self,
        credential: SecretStr,
        org: ObjectId,
        agent: ObjectId,
        pin: VersionPin | None = None,
    ) -> AgentVersionDocument:
        principal = await self._auth.authenticate_access_token(
            credential.get_secret_value()
        )
        authorized = await resolve_organization_principal(self._db, principal, org)
        if not authorized.has_permission("organization.update"):
            raise RuntimeUnavailable()
        state = await runtime_v9_state(self._db)
        if (
            type(state["version"]) is not int
            or state["version"] not in (9, 10)
            or state["missing"]
        ):
            raise RuntimeUnavailable()
        current = await self._agents.active_version_id(org, agent)
        if current is None:
            raise RuntimeUnavailable()
        version_id = pin.version_id if pin else current
        version = await self._agents.get_version(org, agent, version_id)
        if (
            version is None
            or version.id != version_id
            or version.agent_id != agent
            or version.organization_id != org
            or configuration_hash(version.configuration) != version.configuration_hash
            or (
                pin
                and (
                    version.ordinal != pin.ordinal
                    or version.configuration_hash != pin.configuration_hash
                )
            )
        ):
            raise RuntimeUnavailable()
        pins = version.configuration.knowledge_revisions
        if pins and (
            state["version"] != 10
            or not await MongoKnowledgeRepository(self._db).eligible(str(org), pins)
        ):
            raise RuntimeUnavailable()
        return version

    async def open(
        self,
        credential: SecretStr,
        organization_id: ObjectId,
        agent_id: ObjectId,
        *,
        channel: str = "text",
    ) -> PublishedConversation:
        try:
            if (
                channel != "text"
                or not isinstance(organization_id, ObjectId)
                or not isinstance(agent_id, ObjectId)
            ):
                raise RuntimeUnavailable()
            key = (organization_id, agent_id)
            policy = self._policies[key]
            async with asyncio.timeout(5):
                version = await self._resolve(credential, *key)
            pin = VersionPin(
                *key, version.id, version.ordinal, version.configuration_hash
            )

            async def authorize() -> None:
                await self._resolve(credential, *key, pin)
                if self._policies.get(key) is not policy:
                    raise RuntimeUnavailable()

            if self._policies.get(key) is not policy:
                raise RuntimeUnavailable()
            pins = version.configuration.knowledge_revisions
            effective = replace(
                policy,
                knowledge_source_pins=MappingProxyType(dict(pins)),
                knowledge_retriever=PinnedKnowledgeRetriever(
                    MongoKnowledgeRepository(self._db), DeterministicOfflineEmbedding()
                )
                if pins
                else None,
            )
            engine = compile_simulation(
                version.configuration,
                effective,
                str(organization_id),
                str(agent_id),
                authorize,
            )
            return PublishedConversation(
                pin,
                engine,
                authorize,
                version.configuration.usage_limits.get("max_turns", 100),
            )
        except Exception:
            raise RuntimeUnavailable() from None
