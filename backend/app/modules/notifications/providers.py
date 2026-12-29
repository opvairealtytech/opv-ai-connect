from typing import Protocol


class NotificationProvider(Protocol):
    async def send(
        self,
        channel: str,
        recipient: str,
        message: str,
        *,
        idempotency_key: str,
    ) -> None: ...


class MockNotificationProvider:
    def __init__(self) -> None:
        self.deliveries: list[tuple[str, str, str]] = []
        self.failure = False
        self._keys: set[str] = set()

    async def send(
        self,
        channel: str,
        recipient: str,
        message: str,
        *,
        idempotency_key: str,
    ) -> None:
        if self.failure:
            raise RuntimeError("Notification provider unavailable")
        if idempotency_key in self._keys:
            return
        self._keys.add(idempotency_key)
        self.deliveries.append((channel, recipient, message))
