"""Domain enums, normalization helpers, and device parsing for auth."""

from __future__ import annotations

import re
from enum import StrEnum
from urllib.parse import urlsplit

import phonenumbers
import pycountry
from user_agents import parse as parse_user_agent  # type: ignore[import-untyped]

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_OTP_RE = re.compile(r"^[0-9]{6}$")


class OtpChannel(StrEnum):
    EMAIL = "email"
    PHONE = "phone"


class OtpPurpose(StrEnum):
    REGISTRATION_EMAIL = "registration_email"
    REGISTRATION_PHONE = "registration_phone"
    LOGIN_EMAIL = "login_email"
    LOGIN_PHONE = "login_phone"
    STEP_UP_EMAIL = "step_up_email"
    STEP_UP_PHONE = "step_up_phone"
    CONTACT_CHANGE_EMAIL = "contact_change_email"
    CONTACT_CHANGE_PHONE = "contact_change_phone"


def normalize_email(value: str) -> str:
    cleaned = value.strip().lower()
    if not cleaned or len(cleaned) > 254 or _EMAIL_RE.fullmatch(cleaned) is None:
        raise ValueError("Enter a valid email address.")
    local, domain = cleaned.rsplit("@", 1)
    if (
        not local
        or len(local) > 64
        or ".." in cleaned
        or domain.startswith(".")
        or domain.endswith(".")
    ):
        raise ValueError("Enter a valid email address.")
    return cleaned


def normalize_country_code(value: str) -> str:
    code = value.strip().upper()
    if len(code) != 2 or pycountry.countries.get(alpha_2=code) is None:
        raise ValueError("Select a valid 2-letter country code.")
    return code


def normalize_website(value: str) -> str:
    cleaned = value.strip()
    if not cleaned or len(cleaned) > 512:
        raise ValueError("Enter a valid company website URL.")
    parsed = urlsplit(cleaned)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or "." not in parsed.hostname
    ):
        raise ValueError(
            "Company website must start with http:// or https:// "
            "and include a valid domain."
        )
    return cleaned


def normalize_phone_number(phone_number: str, country_code: str | None = None) -> str:
    raw = phone_number.strip()
    if not raw:
        raise ValueError("Enter a valid mobile number.")
    region = normalize_country_code(country_code) if country_code else None
    if not raw.startswith("+") and region is None:
        raise ValueError(
            "Enter the mobile number in international E.164 format "
            "(e.g. +919876543210)."
        )
    try:
        parsed = phonenumbers.parse(raw, region)
    except phonenumbers.NumberParseException as exc:
        raise ValueError(
            "Enter a valid mobile number for the selected country."
        ) from exc
    if not phonenumbers.is_valid_number(parsed):
        raise ValueError("Enter a valid mobile number for the selected country.")
    if region is not None:
        expected_region = phonenumbers.region_code_for_number(parsed)
        if expected_region != region:
            raise ValueError("Mobile number does not match the selected country.")
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


def validate_otp_code(value: str) -> str:
    cleaned = value.strip()
    if _OTP_RE.fullmatch(cleaned) is None:
        raise ValueError("Enter the 6-digit verification code.")
    return cleaned


def summarize_device(user_agent_header: str | None) -> str:
    if not user_agent_header:
        return "Unknown device"
    ua = parse_user_agent(user_agent_header[:512])
    browser = ua.browser.family or "Browser"
    os_name = ua.os.family or "OS"
    return f"{browser} on {os_name}"
