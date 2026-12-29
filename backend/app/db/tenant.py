from pydantic import ConfigDict

from app.db.base import InputModel, MongoObjectId


class OrganizationContext(InputModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    organization_id: MongoObjectId
    actor_user_id: MongoObjectId
