from pydantic import Field

from app.db.base import InputModel, MongoObjectId, UTCDateTime
from app.db.fields import EmailAddress
from app.modules.memberships.invitations_models import InvitationStatus


class InvitationCreate(InputModel):
    email: EmailAddress
    role_id: MongoObjectId


class InvitationResponse(InputModel):
    id: MongoObjectId
    email: str
    role_id: MongoObjectId
    status: InvitationStatus
    expires_at: UTCDateTime
    resend_count: int
    created_at: UTCDateTime


class InvitationAccept(InputModel):
    token: str = Field(min_length=32, max_length=256)


class MemberRoleUpdate(InputModel):
    role_id: MongoObjectId
