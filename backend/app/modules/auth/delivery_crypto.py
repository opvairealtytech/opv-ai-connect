import json
from typing import Literal

from cryptography.fernet import Fernet, InvalidToken
from pydantic import SecretStr


class InvalidDeliveryPayload(ValueError):
    pass


class OtpDeliveryCipher:
    def __init__(self, key: SecretStr) -> None:
        self._fernet = Fernet(key.get_secret_value().encode("ascii"))

    def encrypt(
        self,
        *,
        kind: Literal["identity", "otp", "registration"],
        challenge_id: str,
        value: str,
        channel: str,
        purpose: str,
    ) -> str:
        payload = json.dumps(
            {
                "kind": kind,
                "challenge_id": challenge_id,
                "channel": channel,
                "purpose": purpose,
                "value": value,
            },
            separators=(",", ":"),
        ).encode()
        return self._fernet.encrypt(payload).decode("ascii")

    def decrypt(
        self,
        ciphertext: str,
        *,
        kind: Literal["identity", "otp", "registration"],
        challenge_id: str,
        channel: str,
        purpose: str,
    ) -> str:
        try:
            payload = json.loads(self._fernet.decrypt(ciphertext.encode("ascii")))
        except (InvalidToken, UnicodeEncodeError, json.JSONDecodeError):
            raise InvalidDeliveryPayload from None
        if not isinstance(payload, dict) or any(
            payload.get(key) != expected
            for key, expected in (
                ("kind", kind),
                ("challenge_id", challenge_id),
                ("channel", channel),
                ("purpose", purpose),
            )
        ):
            raise InvalidDeliveryPayload
        value = payload.get("value")
        if not isinstance(value, str) or not value:
            raise InvalidDeliveryPayload
        return value
