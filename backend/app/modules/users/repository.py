from pydantic import ValidationError
from pymongo.asynchronous.client_session import AsyncClientSession

from app.db.base import MongoObjectId, utc_now
from app.db.exceptions import DuplicateRecordError
from app.db.repository import (
    Database,
    find_document,
    insert_document,
    update_document,
)
from app.modules.auth.otp_repository import ActiveOtpChallengeRepository
from app.modules.auth.schemas import RegistrationCreate
from app.modules.users.models import OnboardingStatus, UserDocument, UserStatus
from app.modules.users.schemas import UserCreate, UserUpdate


def normalize_email(email: str) -> str:
    return email.strip().casefold()


class InvalidStoredIdentity(Exception):
    """A matching account exists but its stored fields fail validation."""


class UserRepository:
    def __init__(self, database: Database) -> None:
        self._database = database
        self._collection = database["users"]

    async def create(self, data: UserCreate) -> UserDocument:
        now = utc_now()
        document = UserDocument(
            email=data.email,
            normalized_email=normalize_email(data.email),
            full_name=data.full_name,
            phone_number=data.phone_number,
            avatar_url=data.avatar_url,
            created_at=now,
            updated_at=now,
        )
        return await insert_document(self._collection, document, "User")

    async def create_pending_registration(
        self,
        data: RegistrationCreate,
        *,
        terms_version: str,
    ) -> UserDocument:
        now = utc_now()
        email = str(data.email)
        first_name = str(data.first_name)
        last_name = str(data.last_name)
        marketing_consent = data.marketing_consent
        document = UserDocument(
            email=email,
            normalized_email=normalize_email(email),
            full_name=f"{first_name} {last_name}",
            first_name=first_name,
            last_name=last_name,
            country_code=str(data.country_code),
            company_website=data.company_website,
            phone_number=data.phone_number,
            marketing_consent=marketing_consent,
            marketing_consent_at=now if marketing_consent else None,
            terms_accepted_at=now,
            terms_version=terms_version,
            status=UserStatus.PENDING,
            onboarding_status=OnboardingStatus.PENDING_EMAIL_VERIFICATION,
            email_verified_at=None,
            phone_verified_at=None,
            created_at=now,
            updated_at=now,
        )
        return await insert_document(
            self._collection,
            document,
            "User",
        )

    async def replace_pending_email(
        self,
        user_id: MongoObjectId,
        *,
        new_email: str,
        session: AsyncClientSession | None = None,
    ) -> UserDocument | None:
        duplicate = await find_document(
            self._collection,
            {
                "normalized_email": normalize_email(new_email),
                "deleted_at": None,
            },
            UserDocument,
            session=session,
        )
        if duplicate is not None and duplicate.id != user_id:
            raise DuplicateRecordError("User")
        return await update_document(
            self._collection,
            {
                "_id": user_id,
                "status": UserStatus.PENDING.value,
                "deleted_at": None,
                "email_verified_at": None,
                "onboarding_status": (
                    OnboardingStatus.PENDING_EMAIL_VERIFICATION.value
                ),
            },
            {
                "email": new_email,
                "normalized_email": normalize_email(new_email),
                "email_verified_at": None,
                "phone_verified_at": None,
                "onboarding_status": (
                    OnboardingStatus.PENDING_EMAIL_VERIFICATION.value
                ),
                "updated_at": utc_now(),
            },
            UserDocument,
            "User",
            session=session,
        )

    async def replace_pending_phone(
        self,
        user_id: MongoObjectId,
        *,
        new_phone: str,
        session: AsyncClientSession | None = None,
    ) -> UserDocument | None:
        duplicate = await find_document(
            self._collection,
            {
                "phone_number": new_phone,
                "deleted_at": None,
            },
            UserDocument,
            session=session,
        )
        if duplicate is not None and duplicate.id != user_id:
            raise DuplicateRecordError("User")
        return await update_document(
            self._collection,
            {
                "_id": user_id,
                "status": UserStatus.PENDING.value,
                "deleted_at": None,
                "email_verified_at": {"$ne": None},
                "phone_verified_at": None,
                "onboarding_status": (
                    OnboardingStatus.PENDING_PHONE_VERIFICATION.value
                ),
            },
            {
                "phone_number": new_phone,
                "phone_verified_at": None,
                "updated_at": utc_now(),
            },
            UserDocument,
            "User",
            session=session,
        )

    async def mark_email_verified(
        self,
        user_id: MongoObjectId,
        *,
        expected_email: str,
    ) -> UserDocument | None:
        now = utc_now()
        return await update_document(
            self._collection,
            {
                "_id": user_id,
                "normalized_email": normalize_email(expected_email),
                "status": UserStatus.PENDING.value,
                "deleted_at": None,
                "email_verified_at": None,
                "onboarding_status": (
                    OnboardingStatus.PENDING_EMAIL_VERIFICATION.value
                ),
            },
            {
                "email_verified_at": now,
                "onboarding_status": OnboardingStatus.PENDING_PHONE_VERIFICATION.value,
                "updated_at": now,
            },
            UserDocument,
            "User",
        )

    async def mark_phone_verified(
        self,
        user_id: MongoObjectId,
        *,
        expected_phone_number: str,
    ) -> UserDocument | None:
        now = utc_now()
        return await update_document(
            self._collection,
            {
                "_id": user_id,
                "phone_number": expected_phone_number,
                "status": UserStatus.PENDING.value,
                "deleted_at": None,
                "email_verified_at": {"$ne": None},
                "phone_verified_at": None,
                "onboarding_status": (
                    OnboardingStatus.PENDING_PHONE_VERIFICATION.value
                ),
            },
            {
                "phone_verified_at": now,
                "status": UserStatus.ACTIVE.value,
                "onboarding_status": OnboardingStatus.COMPLETED.value,
                "updated_at": now,
            },
            UserDocument,
            "User",
        )

    async def record_login(
        self,
        user_id: MongoObjectId,
        *,
        expected_email: str | None = None,
        expected_phone_number: str | None = None,
    ) -> UserDocument | None:
        if (expected_email is None) == (expected_phone_number is None):
            raise ValueError("Provide exactly one login identity")
        now = utc_now()
        query: dict[str, object] = {
            "_id": user_id,
            "status": UserStatus.ACTIVE.value,
            "deleted_at": None,
            "email_verified_at": {"$ne": None},
            "onboarding_status": OnboardingStatus.COMPLETED.value,
        }
        if expected_email is not None:
            query["normalized_email"] = normalize_email(expected_email)
        if expected_phone_number is not None:
            query["phone_number"] = expected_phone_number
            query["phone_verified_at"] = {"$ne": None}
        return await update_document(
            self._collection,
            query,
            {"last_login_at": now, "updated_at": now},
            UserDocument,
            "User",
        )

    async def complete_onboarding(
        self,
        user_id: MongoObjectId,
    ) -> UserDocument | None:
        now = utc_now()
        return await update_document(
            self._collection,
            {
                "_id": user_id,
                "deleted_at": None,
                "email_verified_at": {"$ne": None},
                "phone_verified_at": {"$ne": None},
                "onboarding_status": OnboardingStatus.PENDING_ONBOARDING.value,
                "status": UserStatus.PENDING.value,
            },
            {
                "status": UserStatus.ACTIVE.value,
                "onboarding_status": OnboardingStatus.COMPLETED.value,
                "updated_at": now,
            },
            UserDocument,
            "User",
        )

    async def get(
        self,
        user_id: MongoObjectId,
        *,
        session: AsyncClientSession | None = None,
    ) -> UserDocument | None:
        # An invalid account cannot act as a principal or receive a challenge.
        try:
            return await find_document(
                self._collection,
                {"_id": user_id, "deleted_at": None},
                UserDocument,
                session=session,
            )
        except ValidationError:
            return None

    async def _find_identity(self, query: dict[str, str]) -> UserDocument | None:
        # Returning None here would let registration treat the identity as free.
        try:
            return await find_document(
                self._collection, {**query, "deleted_at": None}, UserDocument
            )
        except ValidationError:
            raise InvalidStoredIdentity from None

    async def get_by_email(self, email: str) -> UserDocument | None:
        return await self._find_identity({"normalized_email": normalize_email(email)})

    async def get_by_phone(self, phone_number: str) -> UserDocument | None:
        return await self._find_identity({"phone_number": phone_number})

    async def replace_email(
        self,
        user_id: MongoObjectId,
        *,
        expected_email: str,
        new_email: str,
        session: AsyncClientSession | None = None,
    ) -> UserDocument | None:
        now = utc_now()
        return await update_document(
            self._collection,
            {
                "_id": user_id,
                "status": UserStatus.ACTIVE.value,
                "deleted_at": None,
                "normalized_email": normalize_email(expected_email),
            },
            {
                "email": new_email,
                "normalized_email": normalize_email(new_email),
                "email_verified_at": now,
                "updated_at": now,
            },
            UserDocument,
            "User",
            session=session,
        )

    async def replace_phone(
        self,
        user_id: MongoObjectId,
        *,
        expected_phone: str,
        new_phone: str,
        session: AsyncClientSession | None = None,
    ) -> UserDocument | None:
        now = utc_now()
        return await update_document(
            self._collection,
            {
                "_id": user_id,
                "status": UserStatus.ACTIVE.value,
                "deleted_at": None,
                "phone_number": expected_phone,
            },
            {
                "phone_number": new_phone,
                "phone_verified_at": now,
                "updated_at": now,
            },
            UserDocument,
            "User",
            session=session,
        )

    async def update(
        self, user_id: MongoObjectId, data: UserUpdate
    ) -> UserDocument | None:
        changes = data.model_dump(mode="python", exclude_unset=True)
        query: dict[str, object] = {
            "_id": user_id,
            "status": UserStatus.ACTIVE.value,
            "deleted_at": None,
        }
        email_changed = False
        phone_changed = False
        if "email" in changes:
            existing = await find_document(
                self._collection,
                query,
                UserDocument,
            )
            if existing is None:
                return None
            normalized_email = normalize_email(str(changes["email"]))
            email_changed = normalized_email != existing.normalized_email
            if email_changed:
                duplicate = await find_document(
                    self._collection,
                    {
                        "normalized_email": normalized_email,
                        "deleted_at": None,
                    },
                    UserDocument,
                )
                if duplicate is not None and duplicate.id != user_id:
                    raise DuplicateRecordError("User")
                changes["normalized_email"] = normalized_email
                now = utc_now()
                changes["email_verified_at"] = None
                changes["phone_verified_at"] = None
                changes["onboarding_status"] = (
                    OnboardingStatus.PENDING_EMAIL_VERIFICATION.value
                )
                changes["updated_at"] = now
                query["normalized_email"] = existing.normalized_email
        if "phone_number" in changes:
            existing = await find_document(
                self._collection,
                query,
                UserDocument,
            )
            if existing is None:
                return None
            phone_changed = changes["phone_number"] != existing.phone_number
            if phone_changed:
                now = utc_now()
                changes["phone_verified_at"] = None
                changes["onboarding_status"] = (
                    OnboardingStatus.PENDING_PHONE_VERIFICATION.value
                    if existing.email_verified_at is not None
                    else OnboardingStatus.PENDING_EMAIL_VERIFICATION.value
                )
                changes["updated_at"] = now
        if email_changed or phone_changed:
            await self._database["auth_sessions"].update_many(
                {"user_id": user_id, "revoked_at": None},
                {
                    "$set": {
                        "revoked_at": utc_now(),
                        "revoked_reason": "identity_changed",
                    }
                },
            )
        changes["updated_at"] = utc_now()
        updated = await update_document(
            self._collection,
            query,
            changes,
            UserDocument,
            "User",
        )
        if email_changed and updated is not None:
            await ActiveOtpChallengeRepository(self._database).invalidate_for_user(
                user_id
            )
            await self._database["email_verification_tokens"].update_many(
                {
                    "user_id": user_id,
                    "purpose": "email_verification",
                    "consumed_at": None,
                    "invalidated_at": None,
                },
                {"$set": {"invalidated_at": utc_now()}},
            )
            await self._database["auth_otp_challenges"].update_many(
                {
                    "user_id": user_id,
                    "channel": "email",
                    "consumed_at": None,
                    "invalidated_at": None,
                },
                {"$set": {"invalidated_at": utc_now()}},
            )
        if phone_changed and updated is not None:
            await ActiveOtpChallengeRepository(self._database).invalidate_for_user(
                user_id
            )
            await self._database["auth_otp_challenges"].update_many(
                {
                    "user_id": user_id,
                    "channel": "phone",
                    "consumed_at": None,
                    "invalidated_at": None,
                },
                {"$set": {"invalidated_at": utc_now()}},
            )
        return updated

    async def soft_delete(self, user_id: MongoObjectId) -> UserDocument | None:
        now = utc_now()
        return await update_document(
            self._collection,
            {"_id": user_id, "deleted_at": None},
            {"deleted_at": now, "updated_at": now},
            UserDocument,
            "User",
        )
