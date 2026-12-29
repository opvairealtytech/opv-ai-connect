class DatabaseUnavailableError(RuntimeError):
    """Raised when an application operation requires an unavailable database."""

    def __init__(self) -> None:
        super().__init__("Database unavailable")


class DuplicateRecordError(RuntimeError):
    def __init__(self, entity: str) -> None:
        super().__init__(f"{entity} already exists")


class InvalidReferenceError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("Referenced record is unavailable")


class RecordNotFoundError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("Record not found")


class ImmutableRecordError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("System roles cannot be modified")


def sanitize_migration_message(message: object) -> str:
    import re

    text = str(message).replace("\r", " ").replace("\n", " ").strip()
    text = re.sub(
        r"(?i)(mongodb(?:\+srv)?://)[^\s,;]+",
        r"\1[REDACTED]",
        text,
    )
    text = re.sub(
        r"(?i)((?:password|pwd|username|credential)\s*[=:]\s*)"
        r"[^,\s;]+",
        r"\1[REDACTED]",
        text,
    )
    text = re.sub(
        r"(?i)\bauthorization\s*[=:].*$",
        "authorization=[REDACTED]",
        text,
    )
    text = re.sub(
        r"(?i)\b[^\s@]+@[^\s@]+\.[^\s@]+\b",
        "[REDACTED_EMAIL]",
        text,
    )
    text = re.sub(r"(?i)(token|secret|otp)\s*[=:]\s*[^\s,;]+", r"\1=[REDACTED]", text)
    text = re.sub(r"\s+", " ", text)
    return text[:300] if text else "MongoDB operation failed"


class MigrationOperationError(RuntimeError):
    def __init__(
        self,
        *,
        operation: str,
        collection: str,
        index_name: str | None,
        error_code: int | None,
        error_code_name: str | None,
        message: object,
    ) -> None:
        self.operation = operation
        self.collection = collection
        self.index_name = index_name
        self.error_code = error_code
        self.error_code_name = error_code_name
        self.sanitized_message = sanitize_migration_message(message)
        super().__init__(self.sanitized_message)
