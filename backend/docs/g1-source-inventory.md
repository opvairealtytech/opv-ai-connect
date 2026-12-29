# G1 source inventory

Backend snapshot, 26 December 2026. Public Python identifiers are listed for traceability. Only handlers in the [HTTP reference](g1-frontend-integration.md) are client operations. Internal methods are counted separately. No source values or records are included.

### [app/api/router.py](../app/api/router.py)

- `build_router`

### [app/api/v1/auth.py](../app/api/v1/auth.py)

- `_client_ip`
- `_cookie_path`
- `_set_session_cookies`
- `_clear_session_cookies`
- `_validate_csrf`
- `_token_response`
- `request_registration_otp`
- `verify_registration_otp`
- `request_login_otp`
- `verify_login_otp`
- `refresh_session`
- `logout`
- `get_current_user`
- `list_sessions`
- `revoke_session`
- `logout_all`
- `login_history`
- `request_contact_change`
- `verify_contact_change`
- `resend_contact_change`
- `cancel_contact_change`
- `request_step_up_otp`
- `verify_step_up_otp`

### [app/api/v1/health.py](../app/api/v1/health.py)

- `health`
- `live`
- `database_health`

### [app/api/v1/organization_members.py](../app/api/v1/organization_members.py)

- `_path_object_id`
- `_invitation_cipher`
- `invite_member`
- `pending_invitations`
- `accept_member_invitation`
- `resend_invitation`
- `cancel_invitation`
- `list_members`
- `update_member_role`
- `suspend_member`
- `remove_member`
- `_change_member`
- `list_roles`

### [app/api/v1/organizations.py](../app/api/v1/organizations.py)

- `create_organization`
- `list_organizations`
- `get_organization`
- `update_organization`
- `switch_organization`

### [app/core/config.py](../app/core/config.py)

- **Settings** - validate_sms_allowed_countries, validate_delivery_encryption_key, validate_origins, require_secure_sms_url, validate_mongodb_database, restrict_debug (1 internal methods)
- **AuthWorkerSettings** - 1 declared fields
- **InvitationWorkerSettings** - 1 declared fields
- **MigrationSettings** - 1 declared fields
- **RehearsalMigrationSettings** - 1 declared fields
- **RegistrationCleanupSettings** - 1 declared fields

### [app/core/exceptions.py](../app/core/exceptions.py)

- `error_response`
- `http_error`
- `validation_error`

### [app/core/logging.py](../app/core/logging.py)

- `configure_logging`
- **RequestLog** - dispatch

### [app/core/v8_target.py](../app/core/v8_target.py)

- `validate_restore`
- `approved_atlas_uri`

### [app/db/base.py](../app/db/base.py)

- `parse_object_id`
- `normalize_utc`
- `utc_now`
- `to_bson_value`
- **InputModel** - type
- **MongoDocument** - to_bson

### [app/db/dependencies.py](../app/db/dependencies.py)

- `get_database`

### [app/db/exceptions.py](../app/db/exceptions.py)

- **DatabaseUnavailableError** - type (1 internal methods)
- **DuplicateRecordError** - type (1 internal methods)
- **InvalidReferenceError** - type (1 internal methods)
- **RecordNotFoundError** - type (1 internal methods)
- **ImmutableRecordError** - type (1 internal methods)
- `sanitize_migration_message`
- **MigrationOperationError** - type (1 internal methods)

### [app/db/fields.py](../app/db/fields.py)

- `validate_email_syntax`
- `normalize_e164`
- `validate_country_code`

### [app/db/initialization.py](../app/db/initialization.py)

- **IndexDefinition** - 6 declared fields
- `schema_plan`
- `migration_operation_error`
- `initialize_database`

### [app/db/migration_v7.py](../app/db/migration_v7.py)

- `migration_plan_v7`
- `_migration_error`
- `migrate_v7`

### [app/db/migration_v8.py](../app/db/migration_v8.py)

- **MigrationConflict** - type
- **Plan** - 3 declared fields
- `_same`
- `_check_index`
- `_version`
- `_metadata`
- `inspect_v8`
- `migrate_v8`

### [app/db/mongo.py](../app/db/mongo.py)

- **MongoDatabase** - connected, database, connect, ping, close (1 internal methods)

### [app/db/repository.py](../app/db/repository.py)

- `insert_document`
- `find_document`
- `update_document`
- `list_documents`
- `require_active_user`
- `require_active_organization`

### [app/db/tenant.py](../app/db/tenant.py)

- **OrganizationContext** - 2 declared fields

### [app/integrations/otp/factory.py](../app/integrations/otp/factory.py)

- `build_email_provider`
- `build_sms_provider`

### [app/integrations/otp/providers.py](../app/integrations/otp/providers.py)

- **OtpDeliveryError** - type
- **EmailOtpProvider** - send
- **SmsOtpProvider** - send
- **_RejectRedirects** - redirect_request
- **MockOtpProvider** - send (1 internal methods)
- **SmtpEmailOtpProvider** - send (2 internal methods)
- **HttpSmsOtpProvider** - send (2 internal methods)

### [app/main.py](../app/main.py)

- `database_error`
- `create_app`

### [app/modules/audit/models.py](../app/modules/audit/models.py)

- **ResourceType** - type
- **AuditMetadata** - allow_safe_values_only
- **AuditLogDocument** - 8 declared fields

### [app/modules/audit/repository.py](../app/modules/audit/repository.py)

- **AuditLogRepository** - append, get, list (1 internal methods)

### [app/modules/audit/schemas.py](../app/modules/audit/schemas.py)

- **AuditLogCreate** - 5 declared fields
- **AuditLogResponse** - from_document

### [app/modules/auth/audit_models.py](../app/modules/auth/audit_models.py)

- **AuthAuditEventType** - type
- **AuthAuditEventDocument** - 14 declared fields

### [app/modules/auth/audit_repository.py](../app/modules/auth/audit_repository.py)

- **AuthAuditRepository** - append, has_event, list_history (1 internal methods)

### [app/modules/auth/authorization.py](../app/modules/auth/authorization.py)

- **AuthorizedOrganizationPrincipal** - permissions, has_permission
- `_deny`
- `resolve_organization_principal`
- `assert_can_grant_permissions`
- `assert_can_assign_role`
- `parse_organization_id`
- `get_organization_principal`
- `require_permission`

### [app/modules/auth/contact_change_repository.py](../app/modules/auth/contact_change_repository.py)

- **ContactChangeRepository** - create, increment_attempt, consume, invalidate_for_user, get, get_operation_stage, existing_verified, mark_completed, is_completed (1 internal methods)

### [app/modules/auth/delivery_crypto.py](../app/modules/auth/delivery_crypto.py)

- **InvalidDeliveryPayload** - type
- **OtpDeliveryCipher** - encrypt, decrypt (1 internal methods)

### [app/modules/auth/delivery_outbox.py](../app/modules/auth/delivery_outbox.py)

- **AuthOtpDeliveryOutboxRepository** - create_login_request, create_registration_request, create_delivery, cancel_pending, suppress_challenge, claim_next, promote_to_delivery, begin_delivery_attempt, retry, finish (1 internal methods)

### [app/modules/auth/delivery_worker.py](../app/modules/auth/delivery_worker.py)

- **AuthOtpDeliveryWorker** - process_once, run_forever (11 internal methods)

### [app/modules/auth/dependencies.py](../app/modules/auth/dependencies.py)

- `get_auth_service`
- `get_optional_principal`
- `get_required_principal`
- `get_completed_principal`
- `require_recent_auth`

### [app/modules/auth/device_info.py](../app/modules/auth/device_info.py)

- `summarize_user_agent`

### [app/modules/auth/models.py](../app/modules/auth/models.py)

- **VerificationPurpose** - type
- **OtpChannel** - type
- **OtpPurpose** - type
- **OtpDeliveryStage** - type
- **OtpDeliveryStatus** - type
- **OtpDeliveryErrorCode** - type
- **EmailVerificationTokenDocument** - 7 declared fields
- **OtpChallengeDocument** - 11 declared fields
- **ActiveOtpChallengeDocument** - 16 declared fields
- **AuthOtpDeliveryDocument** - 26 declared fields
- **AuthSessionDocument** - 15 declared fields
- **ContactChangePurpose** - type
- **ContactChangeStage** - type
- **ContactChangeDocument** - 15 declared fields

### [app/modules/auth/otp_repository.py](../app/modules/auth/otp_repository.py)

- **ActiveOtpChallengeRepository** - supersede, get_by_challenge_id, activate, increment_attempt, consume, invalidate, invalidate_for_user, invalidate_contact_change (1 internal methods)
- **OtpChallengeRepository** - create, get, invalidate_previous, invalidate_by_identity, invalidate, increment_attempt, consume (1 internal methods)
- **AuthSessionRepository** - create, get, rotate, revoke, list_active_by_user, revoke_for_user, touch, record_reauthentication (1 internal methods)

### [app/modules/auth/privacy.py](../app/modules/auth/privacy.py)

- `hmac_sha256`
- `verification_token_digest`

### [app/modules/auth/rate_limit_models.py](../app/modules/auth/rate_limit_models.py)

- **AuthRateLimitDocument** - 7 declared fields

### [app/modules/auth/rate_limit_repository.py](../app/modules/auth/rate_limit_repository.py)

- **AuthRateLimitRepository** - increment (1 internal methods)

### [app/modules/auth/repository.py](../app/modules/auth/repository.py)

- **EmailVerificationTokenRepository** - create, invalidate_for_user, consume (1 internal methods)

### [app/modules/auth/schemas.py](../app/modules/auth/schemas.py)

- **RegistrationCreate** - 8 declared fields
- **RegistrationEmailOtpRequest** - validate_country_phone
- **RegistrationPhoneOtpRequest** - 1 declared fields
- **LoginEmailOtpRequest** - 2 declared fields
- **LoginPhoneOtpRequest** - 2 declared fields
- **VerifyOtpRequest** - 2 declared fields
- **OtpAcceptedResponse** - 2 declared fields
- **AuthTokenResponse** - 5 declared fields
- **CurrentUserResponse** - 5 declared fields
- **SessionResponse** - 10 declared fields
- **SessionListResponse** - 1 declared fields
- **LoginHistoryItem** - 9 declared fields
- **LoginHistoryResponse** - 3 declared fields
- **ContactChangeRequest** - 2 declared fields
- **ContactChangeVerifyRequest** - 3 declared fields
- **ContactChangeResponse** - 4 declared fields
- **ContactChangeResendRequest** - 3 declared fields
- **StepUpOtpRequest** - 1 declared fields
- **StepUpVerifiedResponse** - 2 declared fields

### [app/modules/auth/service.py](../app/modules/auth/service.py)

- **AuthPrincipal** - 3 declared fields
- **IssuedTokens** - 6 declared fields
- **AuthService** - request_registration_email, request_registration_phone, request_login, verify_otp, list_login_history, authenticate_access_token, refresh, revoke_session, request_contact_change, verify_contact_change_by_challenge, verify_contact_change, queue_contact_change_notifications, recover_contact_change, resend_contact_change, request_step_up_otp, verify_step_up_otp, cancel_contact_change, list_sessions, revoke_session_for_user, revoke_all_sessions (28 internal methods)
- `decode_bearer_header`

### [app/modules/auth/sms_guard.py](../app/modules/auth/sms_guard.py)

- **SmsDeliveryGuard** - is_country_allowed, consume_quota (4 internal methods)

### [app/modules/memberships/invitation_service.py](../app/modules/memberships/invitation_service.py)

- `invitation_token_digest`
- `transaction`
- `audit`
- `authority`
- `create_invitation`
- `accept_invitation`

### [app/modules/memberships/invitation_worker.py](../app/modules/memberships/invitation_worker.py)

- **InvitationWorker** - process_once (2 internal methods)

### [app/modules/memberships/invitations_models.py](../app/modules/memberships/invitations_models.py)

- **InvitationStatus** - type
- **OrganizationInvitationDocument** - 16 declared fields
- **InvitationOutboxStatus** - type
- **InvitationOutboxDocument** - 16 declared fields

### [app/modules/memberships/invitations_schemas.py](../app/modules/memberships/invitations_schemas.py)

- **InvitationCreate** - 2 declared fields
- **InvitationResponse** - 7 declared fields
- **InvitationAccept** - 1 declared fields
- **MemberRoleUpdate** - 1 declared fields

### [app/modules/memberships/models.py](../app/modules/memberships/models.py)

- **MembershipStatus** - type
- **MembershipDocument** - 8 declared fields

### [app/modules/memberships/repository.py](../app/modules/memberships/repository.py)

- **MembershipRepository** - create, get, get_for_user, list, update (1 internal methods)

### [app/modules/memberships/schemas.py](../app/modules/memberships/schemas.py)

- **MembershipCreate** - 2 declared fields
- **MembershipUpdate** - validate_patch
- **MembershipResponse** - from_document

### [app/modules/notifications/models.py](../app/modules/notifications/models.py)

- **NotificationChannel** - type
- **NotificationStatus** - type
- **NotificationDocument** - 14 declared fields

### [app/modules/notifications/providers.py](../app/modules/notifications/providers.py)

- **NotificationProvider** - send
- **MockNotificationProvider** - send (1 internal methods)

### [app/modules/notifications/repository.py](../app/modules/notifications/repository.py)

- **NotificationRepository** - enqueue, enqueue_if_absent, claim_next, finish, retry, defer (1 internal methods)

### [app/modules/notifications/worker.py](../app/modules/notifications/worker.py)

- **NotificationWorker** - process_once (1 internal methods)

### [app/modules/organizations/models.py](../app/modules/organizations/models.py)

- **OrganizationStatus** - type
- **OrganizationDocument** - validate_timezone

### [app/modules/organizations/repository.py](../app/modules/organizations/repository.py)

- **OrganizationRepository** - create, get, update, soft_delete (1 internal methods)

### [app/modules/organizations/schemas.py](../app/modules/organizations/schemas.py)

- **OrganizationCreate** - validate_timezone
- **OrganizationUpdate** - validate_patch
- **OrganizationResponse** - from_document
- `_validate_timezone`

### [app/modules/organizations/service.py](../app/modules/organizations/service.py)

- **OrganizationInitializationConflict** - type
- `_payload_hash`
- `initialize_organization`

### [app/modules/roles/models.py](../app/modules/roles/models.py)

- **RoleDocument** - name_matches_normalized_name
- **RoleName** - type

### [app/modules/roles/repository.py](../app/modules/roles/repository.py)

- **RoleRepository** - create, create_from_template, get, list, update (2 internal methods)

### [app/modules/roles/schemas.py](../app/modules/roles/schemas.py)

- **RoleCreate** - 3 declared fields
- **RoleUpdate** - validate_patch
- **RoleResponse** - from_document

### [app/modules/roles/templates.py](../app/modules/roles/templates.py)

- **RoleTemplate** - 3 declared fields

### [app/modules/users/models.py](../app/modules/users/models.py)

- **UserStatus** - type
- **OnboardingStatus** - type
- **UserDocument** - email_matches_normalized_email

### [app/modules/users/repository.py](../app/modules/users/repository.py)

- `normalize_email`
- **InvalidStoredIdentity** - type
- **UserRepository** - create, create_pending_registration, mark_email_verified, mark_phone_verified, record_login, complete_onboarding, get, get_by_email, get_by_phone, replace_email, replace_phone, update, soft_delete (2 internal methods)

### [app/modules/users/schemas.py](../app/modules/users/schemas.py)

- **UserCreate** - 4 declared fields
- **UserUpdate** - validate_patch
- **UserResponse** - from_document

### [scripts/auth_delivery_worker.py](../scripts/auth_delivery_worker.py)

- `run_worker`
- `main`

### [scripts/cleanup_abandoned_registrations.py](../scripts/cleanup_abandoned_registrations.py)

- `abandoned_registration_query`
- `fail`
- `run_cleanup`
- `main`

### [scripts/health_check.py](../scripts/health_check.py)

- `main`

### [scripts/initialize_database.py](../scripts/initialize_database.py)

- `print_migration_diagnostic`
- `apply_development_schema`
- `inspect_development_database`
- `main`

### [scripts/invitation_worker.py](../scripts/invitation_worker.py)

- `run_worker`
- `main`

### [scripts/lock.py](../scripts/lock.py)

- `normalize`
- `resolve`
- `main`

### [scripts/migrate_v8.py](../scripts/migrate_v8.py)

- `_run`
- `main`

### [scripts/notification_worker.py](../scripts/notification_worker.py)

- `run_worker`
- `main`

### [scripts/rehearse_migration.py](../scripts/rehearse_migration.py)

- `fail`
- `validate_rehearsal_request`
- `print_migration_diagnostic`
- `inspect_rehearsal_database`
- `main`

### [scripts/rehearse_migration_v7.py](../scripts/rehearse_migration_v7.py)

- `fail`
- `rehearse`
- `main`

### [scripts/rehearse_migration_v8.py](../scripts/rehearse_migration_v8.py)

- `rehearse`
- `main`
