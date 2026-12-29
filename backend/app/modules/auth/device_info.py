from typing import Any

import user_agents  # type: ignore[import-untyped]


def summarize_user_agent(user_agent: str | None) -> dict[str, str | None]:
    if not user_agent or len(user_agent) > 1024:
        return {
            "device_type": "unknown",
            "browser_name": None,
            "browser_version": None,
            "os_name": None,
            "os_version": None,
        }
    try:
        parsed: Any = user_agents.parse(user_agent)
    except (TypeError, ValueError):
        parsed = None
    if parsed is None:
        return {
            "device_type": "unknown",
            "browser_name": None,
            "browser_version": None,
            "os_name": None,
            "os_version": None,
        }
    device_type = (
        "mobile" if parsed.is_mobile else "tablet" if parsed.is_tablet else "desktop"
    )
    return {
        "device_type": device_type,
        "browser_name": parsed.browser.family or None,
        "browser_version": parsed.browser.version_string or None,
        "os_name": parsed.os.family or None,
        "os_version": parsed.os.version_string or None,
    }
