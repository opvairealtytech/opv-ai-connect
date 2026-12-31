from dataclasses import dataclass

from pymongo import ASCENDING, DESCENDING, IndexModel
from pymongo.errors import PyMongoError

from app.db.base import utc_now
from app.db.exceptions import MigrationOperationError
from app.db.repository import Database

SCHEMA_VERSION = 6
SCHEMA_VERSION_COLLECTION = "opv_schema_versions"
SCHEMA_KEY = "opv-ai-connect"

OBJECT_ID = {"bsonType": "objectId"}
UTC_DATE = {"bsonType": "date"}
NULLABLE_DATE = {"bsonType": ["date", "null"]}
NULLABLE_STRING = {"bsonType": ["string", "null"]}

COLLECTION_VALIDATORS: dict[str, dict[str, object]] = {
    "users": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "email",
                "normalized_email",
                "full_name",
                "phone_number",
                "avatar_url",
                "email_verified_at",
                "phone_verified_at",
                "status",
                "last_login_at",
                "created_at",
                "updated_at",
                "deleted_at",
            ],
            "properties": {
                "_id": OBJECT_ID,
                "email": {"bsonType": "string"},
                "normalized_email": {"bsonType": "string"},
                "full_name": {"bsonType": "string"},
                "first_name": NULLABLE_STRING,
                "last_name": NULLABLE_STRING,
                "country_code": NULLABLE_STRING,
                "company_website": NULLABLE_STRING,
                "marketing_consent": {"bsonType": "bool"},
                "marketing_consent_at": NULLABLE_DATE,
                "terms_accepted_at": NULLABLE_DATE,
                "terms_version": NULLABLE_STRING,
                "phone_number": NULLABLE_STRING,
                "avatar_url": NULLABLE_STRING,
                "email_verified_at": NULLABLE_DATE,
                "phone_verified_at": NULLABLE_DATE,
                "status": {
                    "bsonType": "string",
                    "enum": ["pending", "active", "suspended", "deactivated"],
                },
                "onboarding_status": {
                    "bsonType": "string",
                    "enum": [
                        "pending_email_verification",
                        "pending_phone_verification",
                        "pending_onboarding",
                        "completed",
                        "legacy",
                    ],
                },
                "last_login_at": NULLABLE_DATE,
                "created_at": UTC_DATE,
                "updated_at": UTC_DATE,
                "deleted_at": NULLABLE_DATE,
            },
            "additionalProperties": False,
        }
    },
    "organizations": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "name",
                "legal_name",
                "slug",
                "industry",
                "business_email",
                "business_phone",
                "website",
                "country",
                "timezone",
                "status",
                "created_by",
                "created_at",
                "updated_at",
                "deleted_at",
            ],
            "properties": {
                "_id": OBJECT_ID,
                "name": {"bsonType": "string"},
                "legal_name": NULLABLE_STRING,
                "slug": {"bsonType": "string"},
                "industry": NULLABLE_STRING,
                "business_email": NULLABLE_STRING,
                "business_phone": NULLABLE_STRING,
                "website": NULLABLE_STRING,
                "country": NULLABLE_STRING,
                "timezone": {"bsonType": "string"},
                "status": {
                    "bsonType": "string",
                    "enum": ["active", "suspended", "closed"],
                },
                "created_by": OBJECT_ID,
                "created_at": UTC_DATE,
                "updated_at": UTC_DATE,
                "deleted_at": NULLABLE_DATE,
            },
            "additionalProperties": False,
        }
    },
    "memberships": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "organization_id",
                "user_id",
                "role_id",
                "status",
                "invited_by",
                "joined_at",
                "created_at",
                "updated_at",
            ],
            "properties": {
                "_id": OBJECT_ID,
                "organization_id": OBJECT_ID,
                "user_id": OBJECT_ID,
                "role_id": OBJECT_ID,
                "status": {
                    "bsonType": "string",
                    "enum": ["invited", "active", "suspended", "removed"],
                },
                "invited_by": {"bsonType": ["objectId", "null"]},
                "joined_at": NULLABLE_DATE,
                "created_at": UTC_DATE,
                "updated_at": UTC_DATE,
            },
            "additionalProperties": False,
        }
    },
    "roles": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "organization_id",
                "name",
                "normalized_name",
                "description",
                "permissions",
                "is_system_role",
                "created_at",
                "updated_at",
            ],
            "properties": {
                "_id": OBJECT_ID,
                "organization_id": OBJECT_ID,
                "name": {"bsonType": "string"},
                "normalized_name": {"bsonType": "string"},
                "description": NULLABLE_STRING,
                "permissions": {
                    "bsonType": "array",
                    "items": {
                        "bsonType": "string",
                        "enum": [
                            "organization.read",
                            "organization.update",
                            "organization.delete",
                            "members.read",
                            "members.invite",
                            "members.manage",
                            "roles.read",
                            "roles.manage",
                            "audit_logs.read",
                            "knowledge.read",
                            "knowledge.manage",
                        ],
                    },
                },
                "is_system_role": {"bsonType": "bool"},
                "created_at": UTC_DATE,
                "updated_at": UTC_DATE,
            },
            "additionalProperties": False,
        }
    },
    "audit_logs": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "organization_id",
                "actor_user_id",
                "action",
                "resource_type",
                "resource_id",
                "request_id",
                "sanitized_metadata",
                "created_at",
            ],
            "properties": {
                "_id": OBJECT_ID,
                "organization_id": OBJECT_ID,
                "actor_user_id": OBJECT_ID,
                "action": {"bsonType": "string"},
                "resource_type": {
                    "bsonType": "string",
                    "enum": ["user", "organization", "membership", "role"],
                },
                "resource_id": OBJECT_ID,
                "request_id": {"bsonType": "string"},
                "sanitized_metadata": {
                    "bsonType": "object",
                    "required": ["source", "result", "reason_code", "changed_fields"],
                    "properties": {
                        "source": {
                            "bsonType": ["string", "null"],
                            "enum": ["api", "worker", "system", None],
                        },
                        "result": {
                            "bsonType": ["string", "null"],
                            "enum": ["success", "failure", None],
                        },
                        "reason_code": {
                            "bsonType": ["string", "null"],
                            "enum": [
                                "organization_updated",
                                "user_updated",
                                "membership_invited",
                                "membership_updated",
                                "role_created",
                                "role_updated",
                                None,
                            ],
                        },
                        "changed_fields": {
                            "bsonType": "array",
                            "items": {
                                "bsonType": "string",
                                "enum": [
                                    "name",
                                    "legal_name",
                                    "slug",
                                    "industry",
                                    "business_email",
                                    "business_phone",
                                    "website",
                                    "country",
                                    "timezone",
                                    "email",
                                    "full_name",
                                    "phone_number",
                                    "avatar_url",
                                    "status",
                                    "role_id",
                                    "permissions",
                                    "description",
                                ],
                            },
                        },
                    },
                    "additionalProperties": False,
                },
                "created_at": UTC_DATE,
            },
            "additionalProperties": False,
        }
    },
    "email_verification_tokens": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "user_id",
                "token_digest",
                "purpose",
                "created_at",
                "expires_at",
                "consumed_at",
                "invalidated_at",
            ],
            "properties": {
                "_id": OBJECT_ID,
                "user_id": OBJECT_ID,
                "token_digest": {
                    "bsonType": "string",
                    "pattern": "^[a-fA-F0-9]{64}$",
                },
                "purpose": {
                    "bsonType": "string",
                    "enum": ["email_verification"],
                },
                "created_at": UTC_DATE,
                "expires_at": UTC_DATE,
                "consumed_at": NULLABLE_DATE,
                "invalidated_at": NULLABLE_DATE,
            },
            "additionalProperties": False,
        }
    },
    "auth_audit_events": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "event_type",
                "outcome",
                "actor_user_id",
                "normalized_email_hash",
                "ip_hash",
                "request_id",
                "reason_code",
                "created_at",
            ],
            "properties": {
                "_id": OBJECT_ID,
                "event_type": {
                    "bsonType": "string",
                    "enum": [
                        "registration_requested",
                        "verification_requested",
                        "verification_succeeded",
                        "verification_failed",
                        "verification_resent",
                        "rate_limit_exceeded",
                        "login_requested",
                        "login_succeeded",
                        "session_revoked",
                        "refresh_reuse_detected",
                        "contact_change_requested",
                        "contact_change_succeeded",
                        "contact_change_failed",
                        "contact_change_cancelled",
                        "suspicious_activity_detected",
                        "notification_sent",
                        "notification_failed",
                        "step_up_requested",
                        "step_up_succeeded",
                        "step_up_failed",
                    ],
                },
                "outcome": {
                    "bsonType": "string",
                    "minLength": 1,
                    "maxLength": 32,
                },
                "actor_user_id": {"bsonType": ["objectId", "null"]},
                "normalized_email_hash": {
                    "bsonType": ["string", "null"],
                    "pattern": "^[a-fA-F0-9]{64}$",
                },
                "ip_hash": {
                    "bsonType": ["string", "null"],
                    "pattern": "^[a-fA-F0-9]{64}$",
                },
                "request_id": {
                    "bsonType": "string",
                    "minLength": 1,
                    "maxLength": 128,
                },
                "reason_code": NULLABLE_STRING,
                "created_at": UTC_DATE,
                "channel": NULLABLE_STRING,
                "device_type": NULLABLE_STRING,
                "browser_name": NULLABLE_STRING,
                "browser_version": NULLABLE_STRING,
                "os_name": NULLABLE_STRING,
                "os_version": NULLABLE_STRING,
            },
            "additionalProperties": False,
        }
    },
    "auth_rate_limits": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "scope",
                "identifier_hash",
                "window_started_at",
                "expires_at",
                "count",
                "created_at",
                "updated_at",
            ],
            "properties": {
                "_id": OBJECT_ID,
                "scope": {
                    "bsonType": "string",
                    "minLength": 1,
                    "maxLength": 64,
                },
                "identifier_hash": {
                    "bsonType": "string",
                    "pattern": "^[a-fA-F0-9]{64}$",
                },
                "window_started_at": UTC_DATE,
                "expires_at": UTC_DATE,
                "count": {"bsonType": ["int", "long"], "minimum": 0},
                "created_at": UTC_DATE,
                "updated_at": UTC_DATE,
            },
            "additionalProperties": False,
        }
    },
    "auth_otp_challenges": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "challenge_id",
                "user_id",
                "channel",
                "purpose",
                "identifier_digest",
                "otp_digest",
                "attempt_count",
                "created_at",
                "expires_at",
                "consumed_at",
                "invalidated_at",
            ],
            "properties": {
                "_id": OBJECT_ID,
                "challenge_id": {
                    "bsonType": "string",
                    "minLength": 32,
                    "maxLength": 64,
                },
                "user_id": OBJECT_ID,
                "channel": {"bsonType": "string", "enum": ["email", "phone"]},
                "purpose": {
                    "bsonType": "string",
                    "enum": [
                        "registration_email",
                        "registration_phone",
                        "login_email",
                        "login_phone",
                        "contact_existing_email",
                        "contact_new_email",
                        "contact_existing_mobile",
                        "contact_new_mobile",
                        "step_up_email",
                        "step_up_phone",
                    ],
                },
                "identifier_digest": {
                    "bsonType": "string",
                    "pattern": "^[a-fA-F0-9]{64}$",
                },
                "otp_digest": {
                    "bsonType": "string",
                    "pattern": "^[a-fA-F0-9]{64}$",
                },
                "attempt_count": {"bsonType": ["int", "long"], "minimum": 0},
                "created_at": UTC_DATE,
                "expires_at": UTC_DATE,
                "consumed_at": NULLABLE_DATE,
                "invalidated_at": NULLABLE_DATE,
                "contact_change_id": NULLABLE_STRING,
                "contact_stage": NULLABLE_STRING,
            },
            "additionalProperties": False,
        }
    },
    "auth_otp_delivery_outbox": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "challenge_id",
                "user_id",
                "channel",
                "purpose",
                "identity_digest",
                "encrypted_identity",
                "encrypted_registration",
                "otp_digest",
                "encrypted_code",
                "request_id",
                "ip_hash",
                "stage",
                "status",
                "delivery_attempts",
                "available_at",
                "expires_at",
                "lease_until",
                "lease_token",
                "delivered_at",
                "last_error_code",
                "created_at",
                "updated_at",
            ],
            "properties": {
                "_id": OBJECT_ID,
                "challenge_id": {
                    "bsonType": "string",
                    "minLength": 32,
                    "maxLength": 64,
                },
                "generation": {
                    "bsonType": ["int", "long", "null"],
                    "minimum": 1,
                },
                "user_id": {"bsonType": ["objectId", "null"]},
                "channel": {"bsonType": "string", "enum": ["email", "phone"]},
                "purpose": {
                    "bsonType": "string",
                    "enum": [
                        "registration_email",
                        "registration_phone",
                        "login_email",
                        "login_phone",
                        "contact_existing_email",
                        "contact_new_email",
                        "contact_existing_mobile",
                        "contact_new_mobile",
                        "step_up_email",
                        "step_up_phone",
                    ],
                },
                "identity_digest": {
                    "bsonType": "string",
                    "pattern": "^[a-fA-F0-9]{64}$",
                },
                "encrypted_identity": NULLABLE_STRING,
                "encrypted_registration": NULLABLE_STRING,
                "otp_digest": {
                    "bsonType": ["string", "null"],
                    "pattern": "^[a-fA-F0-9]{64}$",
                },
                "encrypted_code": NULLABLE_STRING,
                "request_id": {
                    "bsonType": "string",
                    "minLength": 1,
                    "maxLength": 128,
                },
                "ip_hash": {
                    "bsonType": "string",
                    "pattern": "^[a-fA-F0-9]{64}$",
                },
                "stage": {
                    "bsonType": "string",
                    "enum": ["resolution", "delivery"],
                },
                "status": {
                    "bsonType": "string",
                    "enum": [
                        "pending_resolution",
                        "pending_delivery",
                        "processing",
                        "sent",
                        "suppressed",
                        "failed",
                    ],
                },
                "delivery_attempts": {
                    "bsonType": ["int", "long"],
                    "minimum": 0,
                },
                "available_at": UTC_DATE,
                "expires_at": UTC_DATE,
                "lease_until": NULLABLE_DATE,
                "lease_token": NULLABLE_STRING,
                "delivered_at": NULLABLE_DATE,
                "provider_reference": NULLABLE_STRING,
                "provider_status": NULLABLE_STRING,
                "provider_event_id": NULLABLE_STRING,
                "provider_event_at": {"bsonType": ["date", "null"]},
                "provider_event_rank": {"bsonType": ["int", "long"]},
                "last_error_code": {
                    "bsonType": ["string", "null"],
                    "enum": [
                        "provider_unavailable",
                        "provider_not_configured",
                        "payload_invalid",
                        "attempts_exhausted",
                        None,
                    ],
                },
                "created_at": UTC_DATE,
                "updated_at": UTC_DATE,
                "contact_change_id": NULLABLE_STRING,
                "contact_stage": NULLABLE_STRING,
                "session_id": {"bsonType": ["objectId", "null"]},
            },
            "additionalProperties": False,
        }
    },
    "auth_otp_active_challenges": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "identity_digest",
                "channel",
                "purpose",
                "generation",
                "challenge_id",
                "user_id",
                "otp_digest",
                "attempt_count",
                "created_at",
                "updated_at",
                "expires_at",
                "consumed_at",
                "invalidated_at",
            ],
            "properties": {
                "_id": OBJECT_ID,
                "identity_digest": {
                    "bsonType": "string",
                    "pattern": "^[a-fA-F0-9]{64}$",
                },
                "channel": {"bsonType": "string", "enum": ["email", "phone"]},
                "purpose": {
                    "bsonType": "string",
                    "enum": [
                        "registration_email",
                        "registration_phone",
                        "login_email",
                        "login_phone",
                        "contact_existing_email",
                        "contact_new_email",
                        "contact_existing_mobile",
                        "contact_new_mobile",
                        "step_up_email",
                        "step_up_phone",
                    ],
                },
                "generation": {"bsonType": ["int", "long"], "minimum": 1},
                "challenge_id": {
                    "bsonType": "string",
                    "minLength": 32,
                    "maxLength": 64,
                },
                "user_id": {"bsonType": ["objectId", "null"]},
                "otp_digest": {
                    "bsonType": ["string", "null"],
                    "pattern": "^[a-fA-F0-9]{64}$",
                },
                "attempt_count": {"bsonType": ["int", "long"], "minimum": 0},
                "created_at": UTC_DATE,
                "updated_at": UTC_DATE,
                "expires_at": UTC_DATE,
                "consumed_at": NULLABLE_DATE,
                "invalidated_at": NULLABLE_DATE,
                "contact_change_id": NULLABLE_STRING,
                "contact_stage": NULLABLE_STRING,
                "session_id": {"bsonType": ["objectId", "null"]},
            },
            "additionalProperties": False,
        }
    },
    "notification_outbox": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "notification_id",
                "contact_change_id",
                "user_id",
                "channel",
                "encrypted_recipient",
                "encrypted_message",
                "status",
                "attempts",
                "available_at",
                "expires_at",
                "lease_until",
                "lease_token",
                "created_at",
                "updated_at",
            ],
            "properties": {
                "_id": OBJECT_ID,
                "notification_id": {"bsonType": "string"},
                "contact_change_id": {"bsonType": "string"},
                "user_id": OBJECT_ID,
                "channel": {"bsonType": "string", "enum": ["email", "sms"]},
                "encrypted_recipient": {"bsonType": "string"},
                "encrypted_message": {"bsonType": "string"},
                "status": {
                    "bsonType": "string",
                    "enum": ["pending", "processing", "sent", "failed"],
                },
                "attempts": {"bsonType": ["int", "long"], "minimum": 0},
                "available_at": UTC_DATE,
                "expires_at": UTC_DATE,
                "lease_until": NULLABLE_DATE,
                "lease_token": NULLABLE_STRING,
                "created_at": UTC_DATE,
                "updated_at": UTC_DATE,
                "provider_reference": NULLABLE_STRING,
                "provider_status": NULLABLE_STRING,
                "provider_event_id": NULLABLE_STRING,
                "provider_event_at": {"bsonType": ["date", "null"]},
                "provider_event_rank": {"bsonType": ["int", "long"]},
            },
            "additionalProperties": False,
        }
    },
    "provider_webhook_events": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "provider",
                "event_id",
                "event_type",
                "provider_reference",
                "payload_digest",
                "event_at",
                "received_at",
            ],
            "properties": {
                "_id": OBJECT_ID,
                "provider": {"bsonType": "string", "enum": ["resend"]},
                "event_id": {"bsonType": "string", "minLength": 1, "maxLength": 128},
                "event_type": {"bsonType": "string", "minLength": 1, "maxLength": 32},
                "provider_reference": {
                    "bsonType": "string",
                    "minLength": 1,
                    "maxLength": 128,
                },
                "payload_digest": {
                    "bsonType": "string",
                    "pattern": "^[a-fA-F0-9]{64}$",
                },
                "event_at": UTC_DATE,
                "received_at": UTC_DATE,
            },
            "additionalProperties": False,
        }
    },
    "auth_sessions": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "user_id",
                "refresh_generation",
                "refresh_token_digest",
                "identity_digest",
                "created_at",
                "expires_at",
                "last_used_at",
                "revoked_at",
                "revoked_reason",
            ],
            "properties": {
                "_id": OBJECT_ID,
                "user_id": OBJECT_ID,
                "refresh_generation": {"bsonType": ["int", "long"], "minimum": 0},
                "refresh_token_digest": {
                    "bsonType": "string",
                    "pattern": "^[a-fA-F0-9]{64}$",
                },
                "identity_digest": {
                    "bsonType": "string",
                    "pattern": "^[a-fA-F0-9]{64}$",
                },
                "created_at": UTC_DATE,
                "expires_at": UTC_DATE,
                "last_used_at": UTC_DATE,
                "last_reauthenticated_at": NULLABLE_DATE,
                "revoked_at": NULLABLE_DATE,
                "revoked_reason": NULLABLE_STRING,
                "device_type": {"bsonType": ["string", "null"], "maxLength": 16},
                "browser_name": NULLABLE_STRING,
                "browser_version": NULLABLE_STRING,
                "os_name": NULLABLE_STRING,
                "os_version": NULLABLE_STRING,
            },
            "additionalProperties": False,
        }
    },
    "auth_contact_change_challenges": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "challenge_id",
                "user_id",
                "purpose",
                "operation_id",
                "stage",
                "current_identity_hash",
                "target_identity_hash",
                "target_identity_encrypted",
                "otp_digest",
                "attempt_count",
                "created_at",
                "expires_at",
                "consumed_at",
                "invalidated_at",
                "completed_at",
            ],
            "properties": {
                "_id": OBJECT_ID,
                "challenge_id": {
                    "bsonType": "string",
                    "minLength": 32,
                    "maxLength": 64,
                },
                "user_id": OBJECT_ID,
                "purpose": {"bsonType": "string", "enum": ["email", "mobile"]},
                "operation_id": {
                    "bsonType": "string",
                    "minLength": 32,
                    "maxLength": 64,
                },
                "stage": {"bsonType": "string", "enum": ["existing", "new"]},
                "current_identity_hash": {
                    "bsonType": "string",
                    "pattern": "^[a-fA-F0-9]{64}$",
                },
                "target_identity_hash": {
                    "bsonType": "string",
                    "pattern": "^[a-fA-F0-9]{64}$",
                },
                "target_identity_encrypted": NULLABLE_STRING,
                "otp_digest": {
                    "bsonType": "string",
                    "pattern": "^[a-fA-F0-9]{64}$",
                },
                "attempt_count": {"bsonType": ["int", "long"], "minimum": 0},
                "created_at": UTC_DATE,
                "expires_at": UTC_DATE,
                "consumed_at": NULLABLE_DATE,
                "invalidated_at": NULLABLE_DATE,
                "completed_at": NULLABLE_DATE,
            },
            "additionalProperties": False,
        }
    },
}


@dataclass(frozen=True, slots=True)
class IndexDefinition:
    collection: str
    name: str
    keys: tuple[tuple[str, int], ...]
    unique: bool = False
    expire_after_seconds: int | None = None
    partial_filter_expression: dict[str, object] | None = None


INDEX_DEFINITIONS = (
    IndexDefinition(
        "users", "users_normalized_email_uq", (("normalized_email", ASCENDING),), True
    ),
    IndexDefinition(
        "users",
        "users_phone_number_uq",
        (("phone_number", ASCENDING),),
        True,
        partial_filter_expression={"phone_number": {"$type": "string"}},
    ),
    IndexDefinition(
        "organizations", "organizations_slug_uq", (("slug", ASCENDING),), True
    ),
    IndexDefinition(
        "memberships",
        "memberships_org_user_uq",
        (("organization_id", ASCENDING), ("user_id", ASCENDING)),
        True,
    ),
    IndexDefinition(
        "memberships",
        "memberships_org_status_created",
        (
            ("organization_id", ASCENDING),
            ("status", ASCENDING),
            ("created_at", DESCENDING),
        ),
    ),
    IndexDefinition(
        "memberships",
        "memberships_org_created",
        (("organization_id", ASCENDING), ("created_at", DESCENDING)),
    ),
    IndexDefinition(
        "memberships",
        "memberships_user_status_org",
        (
            ("user_id", ASCENDING),
            ("status", ASCENDING),
            ("organization_id", ASCENDING),
        ),
    ),
    IndexDefinition(
        "roles",
        "roles_org_normalized_name_uq",
        (("organization_id", ASCENDING), ("normalized_name", ASCENDING)),
        True,
    ),
    IndexDefinition(
        "audit_logs",
        "audit_logs_org_created",
        (("organization_id", ASCENDING), ("created_at", DESCENDING)),
    ),
    IndexDefinition(
        "audit_logs",
        "audit_logs_org_actor_created",
        (
            ("organization_id", ASCENDING),
            ("actor_user_id", ASCENDING),
            ("created_at", DESCENDING),
        ),
    ),
    IndexDefinition(
        "email_verification_tokens",
        "email_verification_tokens_digest_uq",
        (("token_digest", ASCENDING),),
        True,
    ),
    IndexDefinition(
        "email_verification_tokens",
        "email_verification_tokens_user_created",
        (("user_id", ASCENDING), ("created_at", DESCENDING)),
    ),
    IndexDefinition(
        "email_verification_tokens",
        "email_verification_tokens_expires_ttl",
        (("expires_at", ASCENDING),),
        False,
        0,
    ),
    IndexDefinition(
        "auth_audit_events",
        "auth_audit_events_created",
        (("created_at", DESCENDING),),
    ),
    IndexDefinition(
        "auth_audit_events",
        "auth_audit_events_request_created",
        (("request_id", ASCENDING), ("created_at", DESCENDING)),
    ),
    IndexDefinition(
        "auth_audit_events",
        "auth_audit_events_email_created",
        (("normalized_email_hash", ASCENDING), ("created_at", DESCENDING)),
    ),
    IndexDefinition(
        "auth_rate_limits",
        "auth_rate_limits_scope_identifier_window_uq",
        (
            ("scope", ASCENDING),
            ("identifier_hash", ASCENDING),
            ("window_started_at", ASCENDING),
        ),
        True,
    ),
    IndexDefinition(
        "auth_rate_limits",
        "auth_rate_limits_expires_ttl",
        (("expires_at", ASCENDING),),
        False,
        0,
    ),
    IndexDefinition(
        "auth_otp_challenges",
        "auth_otp_challenges_challenge_id_uq",
        (("challenge_id", ASCENDING),),
        True,
    ),
    IndexDefinition(
        "auth_otp_challenges",
        "auth_otp_challenges_otp_digest_uq",
        (("otp_digest", ASCENDING),),
        True,
    ),
    IndexDefinition(
        "auth_otp_challenges",
        "auth_otp_challenges_user_purpose_channel_created",
        (
            ("user_id", ASCENDING),
            ("purpose", ASCENDING),
            ("channel", ASCENDING),
            ("created_at", DESCENDING),
        ),
    ),
    IndexDefinition(
        "auth_otp_challenges",
        "auth_otp_challenges_identity_purpose_channel_created",
        (
            ("identifier_digest", ASCENDING),
            ("purpose", ASCENDING),
            ("channel", ASCENDING),
            ("created_at", DESCENDING),
        ),
    ),
    IndexDefinition(
        "auth_otp_challenges",
        "auth_otp_challenges_expires_ttl",
        (("expires_at", ASCENDING),),
        False,
        0,
    ),
    IndexDefinition(
        "auth_otp_active_challenges",
        "auth_otp_active_challenges_identity_purpose_channel_uq",
        (
            ("identity_digest", ASCENDING),
            ("purpose", ASCENDING),
            ("channel", ASCENDING),
        ),
        True,
    ),
    IndexDefinition(
        "auth_otp_active_challenges",
        "auth_otp_active_challenges_challenge_id_uq",
        (("challenge_id", ASCENDING),),
        True,
    ),
    IndexDefinition(
        "auth_otp_active_challenges",
        "auth_otp_active_challenges_otp_digest_uq",
        (("otp_digest", ASCENDING),),
        True,
        partial_filter_expression={"otp_digest": {"$type": "string"}},
    ),
    IndexDefinition(
        "auth_otp_active_challenges",
        "auth_otp_active_challenges_user_purpose_channel",
        (
            ("user_id", ASCENDING),
            ("purpose", ASCENDING),
            ("channel", ASCENDING),
        ),
    ),
    IndexDefinition(
        "auth_otp_active_challenges",
        "auth_otp_active_challenges_expires_ttl",
        (("expires_at", ASCENDING),),
        False,
        0,
    ),
    IndexDefinition(
        "auth_otp_delivery_outbox",
        "auth_otp_delivery_outbox_challenge_uq",
        (("challenge_id", ASCENDING),),
        True,
    ),
    IndexDefinition(
        "auth_otp_delivery_outbox",
        "auth_otp_delivery_outbox_status_available",
        (("status", ASCENDING), ("available_at", ASCENDING)),
    ),
    IndexDefinition(
        "auth_otp_delivery_outbox",
        "auth_otp_delivery_outbox_expires_ttl",
        (("expires_at", ASCENDING),),
        False,
        0,
    ),
    IndexDefinition(
        "auth_sessions",
        "auth_sessions_refresh_digest_uq",
        (("refresh_token_digest", ASCENDING),),
        True,
    ),
    IndexDefinition(
        "auth_sessions",
        "auth_sessions_user_created",
        (("user_id", ASCENDING), ("created_at", DESCENDING)),
    ),
    IndexDefinition(
        "auth_sessions",
        "auth_sessions_expires_ttl",
        (("expires_at", ASCENDING),),
        False,
        0,
    ),
    IndexDefinition(
        "auth_contact_change_challenges",
        "auth_contact_change_challenges_challenge_id_uq",
        (("challenge_id", ASCENDING),),
        True,
    ),
    IndexDefinition(
        "auth_contact_change_challenges",
        "auth_contact_change_challenges_user_purpose_created",
        (
            ("user_id", ASCENDING),
            ("purpose", ASCENDING),
            ("created_at", DESCENDING),
        ),
    ),
    IndexDefinition(
        "auth_contact_change_challenges",
        "auth_contact_change_challenges_expires_ttl",
        (("expires_at", ASCENDING),),
        False,
        0,
    ),
    IndexDefinition(
        "notification_outbox",
        "notification_outbox_notification_id_uq",
        (("notification_id", ASCENDING),),
        True,
    ),
    IndexDefinition(
        "notification_outbox",
        "notification_outbox_status_available",
        (("status", ASCENDING), ("available_at", ASCENDING)),
    ),
    IndexDefinition(
        "notification_outbox",
        "notification_outbox_expires_ttl",
        (("expires_at", ASCENDING),),
        False,
        0,
    ),
    IndexDefinition(
        "provider_webhook_events",
        "provider_webhook_events_provider_event_uq",
        (("provider", ASCENDING), ("event_id", ASCENDING)),
        True,
    ),
    IndexDefinition(
        "provider_webhook_events",
        "provider_webhook_events_received_ttl",
        (("received_at", ASCENDING),),
        False,
        30 * 24 * 60 * 60,
    ),
)


def schema_plan() -> tuple[str, ...]:
    operations = [
        f"Apply schema version {SCHEMA_VERSION}.",
        "Preserve existing collections, indexes and customer records.",
        "Set missing legacy user onboarding status to legacy.",
        "Set missing legacy marketing consent to false.",
    ]
    operations.extend(
        f"Ensure collection and validator: {collection}."
        for collection in COLLECTION_VALIDATORS
    )
    operations.extend(
        f"Ensure index {index.name} on {index.collection}."
        for index in INDEX_DEFINITIONS
    )
    operations.append(f"Record version in {SCHEMA_VERSION_COLLECTION}.")
    return tuple(operations)


def migration_operation_error(
    exc: PyMongoError,
    *,
    operation: str,
    collection: str,
    index_name: str | None = None,
) -> MigrationOperationError:
    code = getattr(exc, "code", None)
    code_name = getattr(exc, "code_name", None)
    if not isinstance(code_name, str):
        details = getattr(exc, "details", None)
        if isinstance(details, dict):
            candidate = details.get("codeName")
            if isinstance(candidate, str):
                code_name = candidate
    return MigrationOperationError(
        operation=operation,
        collection=collection,
        index_name=index_name,
        error_code=code if isinstance(code, int) else None,
        error_code_name=code_name if isinstance(code_name, str) else None,
        message=getattr(exc, "_message", None) or str(exc),
    )


async def initialize_database(
    database: Database, *, apply: bool = False
) -> tuple[str, ...]:
    plan = schema_plan()
    if not apply:
        return plan

    version_collection = database[SCHEMA_VERSION_COLLECTION]
    try:
        current = await version_collection.find_one(
            {"_id": SCHEMA_KEY},
            {"version": 1},
        )
    except PyMongoError as exc:
        raise migration_operation_error(
            exc,
            operation="read schema version",
            collection=SCHEMA_VERSION_COLLECTION,
        ) from None
    if current is not None:
        version = current.get("version", 0)
        if not isinstance(version, int):
            raise ValueError("Database schema version record is invalid")
        if version < 0:
            raise ValueError("Database schema version is invalid")
        if version > SCHEMA_VERSION:
            raise ValueError("Database schema version is newer than this application")

    try:
        existing = set(await database.list_collection_names())
    except PyMongoError as exc:
        raise migration_operation_error(
            exc,
            operation="list collection names",
            collection="<database>",
        ) from None
    for name, validator in COLLECTION_VALIDATORS.items():
        try:
            if name in existing:
                await database.command(
                    {
                        "collMod": name,
                        "validator": validator,
                        "validationLevel": "strict",
                        "validationAction": "error",
                    }
                )
            else:
                await database.create_collection(
                    name,
                    validator=validator,
                    validationLevel="strict",
                    validationAction="error",
                )
        except PyMongoError as exc:
            raise migration_operation_error(
                exc,
                operation="collMod validator"
                if name in existing
                else "create collection",
                collection=name,
            ) from None

    try:
        await database["users"].update_many(
            {"onboarding_status": {"$exists": False}},
            {"$set": {"onboarding_status": "legacy"}},
        )
    except PyMongoError as exc:
        raise migration_operation_error(
            exc,
            operation="set legacy onboarding status",
            collection="users",
        ) from None
    try:
        await database["users"].update_many(
            {"marketing_consent": {"$exists": False}},
            {"$set": {"marketing_consent": False}},
        )
    except PyMongoError as exc:
        raise migration_operation_error(
            exc,
            operation="set legacy marketing consent",
            collection="users",
        ) from None

    for definition in INDEX_DEFINITIONS:
        if definition.expire_after_seconds is not None and (
            definition.partial_filter_expression is not None
        ):
            index = IndexModel(
                list(definition.keys),
                name=definition.name,
                unique=definition.unique,
                expireAfterSeconds=definition.expire_after_seconds,
                partialFilterExpression=definition.partial_filter_expression,
            )
        elif definition.expire_after_seconds is not None:
            index = IndexModel(
                list(definition.keys),
                name=definition.name,
                unique=definition.unique,
                expireAfterSeconds=definition.expire_after_seconds,
            )
        elif definition.partial_filter_expression is not None:
            index = IndexModel(
                list(definition.keys),
                name=definition.name,
                unique=definition.unique,
                partialFilterExpression=definition.partial_filter_expression,
            )
        else:
            index = IndexModel(
                list(definition.keys),
                name=definition.name,
                unique=definition.unique,
            )
        try:
            await database[definition.collection].create_indexes([index])
        except PyMongoError as exc:
            raise migration_operation_error(
                exc,
                operation="create index",
                collection=definition.collection,
                index_name=definition.name,
            ) from None

    try:
        await version_collection.update_one(
            {"_id": SCHEMA_KEY},
            {
                "$max": {"version": SCHEMA_VERSION},
                "$setOnInsert": {"applied_at": utc_now()},
            },
            upsert=True,
        )
    except PyMongoError as exc:
        raise migration_operation_error(
            exc,
            operation="record schema version",
            collection=SCHEMA_VERSION_COLLECTION,
        ) from None
    return plan
