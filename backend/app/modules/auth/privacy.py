import hashlib
import hmac


def hmac_sha256(secret: str, purpose: str, value: str) -> str:
    if not secret:
        raise ValueError("Authentication privacy secret cannot be empty")
    message = f"{purpose}:{value.strip().casefold()}".encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def verification_token_digest(secret: str, token: str) -> str:
    if not token:
        raise ValueError("Verification token cannot be empty")
    return hmac_sha256(secret, "email_verification_token", token)
