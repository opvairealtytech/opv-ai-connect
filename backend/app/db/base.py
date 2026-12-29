from collections.abc import Mapping
from datetime import UTC, datetime
from enum import Enum
from typing import Annotated

from bson import ObjectId
from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    WithJsonSchema,
)
from pydantic.networks import AnyUrl


def parse_object_id(value: object) -> ObjectId:
    if isinstance(value, ObjectId):
        return value
    if isinstance(value, str) and ObjectId.is_valid(value):
        return ObjectId(value)
    raise ValueError("Expected a valid MongoDB ObjectId")


MongoObjectId = Annotated[
    ObjectId,
    BeforeValidator(parse_object_id),
    PlainSerializer(str, return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "pattern": "^[0-9a-fA-F]{24}$"}),
]


def normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Timestamp must be timezone-aware")
    return value.astimezone(UTC)


UTCDateTime = Annotated[AwareDatetime, AfterValidator(normalize_utc)]


def utc_now() -> datetime:
    return datetime.now(UTC)


def to_bson_value(value: object) -> object:
    if isinstance(value, ObjectId):
        return value
    if isinstance(value, AnyUrl):
        return str(value)
    if isinstance(value, BaseModel):
        return to_bson_value(value.model_dump(mode="python", by_alias=True))
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Mapping):
        return {str(key): to_bson_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [to_bson_value(item) for item in value]
    return value


class InputModel(BaseModel):
    model_config = ConfigDict(
        arbitrary_types_allowed=True,
        extra="forbid",
        populate_by_name=True,
        str_strip_whitespace=True,
        validate_assignment=True,
    )


class MongoDocument(InputModel):
    id: MongoObjectId = Field(default_factory=ObjectId, alias="_id")

    def to_bson(self) -> dict[str, object]:
        document = self.model_dump(mode="python", by_alias=True)
        converted = to_bson_value(document)
        assert isinstance(converted, dict)
        return converted
