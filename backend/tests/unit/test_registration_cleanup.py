from datetime import UTC, datetime

from app.modules.auth.schemas import RegistrationEmailOtpRequest
from scripts.cleanup_abandoned_registrations import abandoned_registration_query


def test_cleanup_query_never_matches_protected_accounts() -> None:
    cutoff = datetime(2026, 1, 1, tzinfo=UTC)
    query = abandoned_registration_query(cutoff)
    assert query["status"] == "pending"
    assert query["email_verified_at"] is None
    assert query["phone_verified_at"] is None
    assert query["deleted_at"] is None
    assert "active" not in str(query)
    assert "suspended" not in str(query)


def test_country_and_mobile_must_be_compatible() -> None:
    valid = RegistrationEmailOtpRequest(
        email="customer@example.org",
        first_name="Casey",
        last_name="Customer",
        country_code="GB",
        company_website="https://example.org",
        phone_number="+447911123456",
        terms_accepted=True,
    )
    assert valid.phone_number == "+447911123456"

    with __import__("pytest").raises(Exception):
        RegistrationEmailOtpRequest(
            email="customer@example.org",
            first_name="Casey",
            last_name="Customer",
            country_code="GB",
            company_website="https://example.org",
            phone_number="+12125550123",
            terms_accepted=True,
        )


def test_iso_country_validation() -> None:
    valid = RegistrationEmailOtpRequest(
        email="customer@example.org",
        first_name="Casey",
        last_name="Customer",
        country_code="GB",
        company_website="https://example.org",
        phone_number="+447911123456",
        terms_accepted=True,
    )
    assert valid.country_code == "GB"
    with __import__("pytest").raises(Exception):
        RegistrationEmailOtpRequest(
            email="customer@example.org",
            first_name="Casey",
            last_name="Customer",
            country_code="XX",
            company_website="https://example.org",
            phone_number="+447911123456",
            terms_accepted=True,
        )
