"""Heater errors reported in the state payload.

The heater sends an ``errors`` list in every state message: the faults it is
showing on its own screen (heat pump, sensor, element and leak), each as
``{"code": "L_24_16", "message": "Floor Leak Detected"}``. The list is empty
when there is no fault. Firmware that predates this does not send the key at
all, which is how "no errors" is told apart from "cannot report errors".
"""

from __future__ import annotations

from typing import Any

ERRORS_KEY = "errors"
NOTIFICATION_ID_TPL = "cala_error_{device_id}"


def parse_errors(payload: dict[str, Any]) -> list[dict[str, str]] | None:
    """Return the active errors, or None when the payload does not report them.

    Malformed entries are skipped rather than failing the whole list, and a
    repeated code is kept once.
    """
    raw = payload.get(ERRORS_KEY)
    if not isinstance(raw, list):
        return None
    errors: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        code = item.get("code")
        if not isinstance(code, str) or not code.strip():
            continue
        code = code.strip()
        if code in seen:
            continue
        seen.add(code)
        message = item.get("message")
        if not isinstance(message, str) or not message.strip():
            message = code
        errors.append({"code": code, "message": message.strip()})
    return errors


def error_summary(errors: list[dict[str, str]]) -> str | None:
    """One line of text for the active errors, worded like the heater's screen."""
    if not errors:
        return None
    codes = ", ".join(e["code"] for e in errors)
    if len(errors) == 1:
        return f"{codes}: {errors[0]['message']}"
    return f"{codes}: Multiple errors occurred"


def notification_message(errors: list[dict[str, str]]) -> str:
    """Body of the Home Assistant notification for the active errors."""
    if len(errors) == 1:
        return f"{errors[0]['message']} ({errors[0]['code']})"
    return "\n".join(f"- {e['message']} ({e['code']})" for e in errors)


class ErrorNotifier:
    """Raises a Home Assistant notification when the set of errors changes.

    One notification per heater, replaced when the errors change and dismissed
    when they clear, so a fault that persists across the heater's once-a-minute
    state messages notifies once rather than every minute.
    """

    def __init__(self, device_id: str, device_name: str) -> None:
        self._device_id = device_id
        self._device_name = device_name
        self._codes: tuple[str, ...] | None = None

    def update(self, errors: list[dict[str, str]]) -> tuple[str, dict[str, str]] | None:
        """Return the persistent_notification service call to make, if any."""
        codes = tuple(sorted(e["code"] for e in errors))
        previous = self._codes
        self._codes = codes
        if codes == previous:
            return None
        notification_id = NOTIFICATION_ID_TPL.format(device_id=self._device_id)
        if codes:
            return (
                "create",
                {
                    "title": f"{self._device_name}: error",
                    "message": notification_message(errors),
                    "notification_id": notification_id,
                },
            )
        if previous:
            return ("dismiss", {"notification_id": notification_id})
        return None
