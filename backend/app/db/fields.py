import re
from typing import Annotated

import phonenumbers
import pycountry
from pydantic import AfterValidator, StringConstraints

_EMAIL_LOCAL_PART = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+$")


def validate_email_syntax(value: str) -> str:
    value = value.strip()
    if len(value) > 254 or value.count("@") != 1:
        raise ValueError("Invalid email address")
    local, domain = value.rsplit("@", 1)
    if (
        not local
        or len(local) > 64
        or local.startswith(".")
        or local.endswith(".")
        or ".." in local
        or _EMAIL_LOCAL_PART.fullmatch(local) is None
    ):
        raise ValueError("Invalid email address")
    labels = domain.split(".")
    if len(labels) < 2 or any(not label for label in labels):
        raise ValueError("Invalid email address")
    if any(
        len(label) > 63
        or label.startswith("-")
        or label.endswith("-")
        or re.fullmatch(r"[A-Za-z0-9-]+", label) is None
        for label in labels
    ):
        raise ValueError("Invalid email address")
    if re.fullmatch(r"[A-Za-z]{2,63}", labels[-1]) is None and not (
        labels[-1].startswith("xn--") and len(labels[-1]) > 4
    ):
        raise ValueError("Invalid email address")
    return value


def normalize_e164(value: str) -> str:
    value = value.strip()
    try:
        parsed = phonenumbers.parse(value, None)
    except phonenumbers.NumberParseException as exc:
        raise ValueError("Invalid mobile number") from exc
    if not phonenumbers.is_valid_number(parsed):
        raise ValueError("Invalid mobile number")
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


EmailAddress = Annotated[
    str,
    StringConstraints(
        strict=True,
        strip_whitespace=True,
        min_length=5,
        max_length=254,
    ),
    AfterValidator(validate_email_syntax),
]

DisplayName = Annotated[
    str,
    StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=200),
]

PhoneNumber = Annotated[
    str,
    StringConstraints(strict=True, strip_whitespace=True, min_length=5, max_length=32),
    AfterValidator(normalize_e164),
]

OrganizationSlug = Annotated[
    str,
    StringConstraints(
        strict=True,
        to_lower=True,
        min_length=2,
        max_length=63,
        pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
    ),
]


def validate_country_code(value: str) -> str:
    value = value.strip().upper()
    if pycountry.countries.get(alpha_2=value) is None:
        raise ValueError("Invalid ISO country code")
    return value


CountryCode = Annotated[
    str,
    StringConstraints(strict=True, strip_whitespace=True, min_length=2, max_length=2),
    AfterValidator(validate_country_code),
]

PermissionIdentifier = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=3,
        max_length=80,
        pattern=r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+$",
    ),
]
