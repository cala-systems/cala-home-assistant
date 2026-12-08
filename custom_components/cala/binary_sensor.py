"""Binary sensors for Cala water heaters.

These entities were previously created by the sensor platform. Because Home
Assistant derives an entity's domain from the platform that adds it rather than
from its class, they landed at ``sensor.*_boost_mode_on`` despite subclassing
BinarySensorEntity -- so they carried no binary device class and could not be
found by a ``binary_sensor`` registry lookup. They now live here, where they
belong. See _async_migrate_binary_sensors in __init__.py for the migration.

The sensor platform owns the MQTT subscription, so these entities take their
updates from a dispatcher signal instead of subscribing a second time.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import (
    BINARY_FIELDS,
    CONF_DEVICE_ID,
    DOMAIN,
    SIGNAL_AVAILABILITY,
    SIGNAL_PAYLOAD,
)
from .entity import CalaBase
from .errors import ErrorNotifier, error_summary, parse_errors
from .helpers import write_state_if_added

_LOGGER = logging.getLogger(__name__)

BINARY_DEVICE_CLASSES = {
    "upper_element_on": BinarySensorDeviceClass.HEAT,
    "lower_element_on": BinarySensorDeviceClass.HEAT,
    "boost_mode_on": BinarySensorDeviceClass.RUNNING,
    "fan_on": BinarySensorDeviceClass.RUNNING,
}


def _coerce_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "on", "1", "yes"):
            return True
        if low in ("false", "off", "0", "no"):
            return False
    return None


class CalaBinarySensor(CalaBase, BinarySensorEntity):
    def __init__(self, device_id: str, device_name: str, key: str, name: str) -> None:
        super().__init__(device_id, device_name)
        self._key = key
        self._attr_name = f"{device_name} {name}"
        self._attr_unique_id = f"cala_{device_id}_{key}"
        self._attr_device_class = BINARY_DEVICE_CLASSES.get(key)
        self._attr_is_on = None
        self._seen = False

    @property
    def available(self) -> bool:
        """Available once the device has actually sent this field.

        Firmware builds differ in which fields they publish, and a field that
        never arrives would otherwise sit at Unknown forever while reporting
        itself available. Only the first sighting flips this, so an
        intermittently absent key keeps the last value rather than flapping.
        """
        return self._attr_available and self._seen

    @callback
    def update_from_payload(self, payload: dict[str, Any]) -> None:
        coerced = _coerce_bool(payload.get(self._key))
        if coerced is None:
            return
        self._attr_is_on = coerced
        self._seen = True


class CalaErrorBinarySensor(CalaBase, BinarySensorEntity):
    """On while the heater is showing an error on its screen.

    The codes and messages are in the attributes, so an automation can both
    trigger on the fault and say what it is.
    """

    def __init__(self, device_id: str, device_name: str) -> None:
        super().__init__(device_id, device_name)
        self._key = "error"
        self._attr_name = f"{device_name} Error"
        self._attr_unique_id = f"cala_{device_id}_error"
        self._attr_device_class = BinarySensorDeviceClass.PROBLEM
        self._attr_is_on = None
        self._attr_extra_state_attributes = {}
        self._seen = False

    @property
    def available(self) -> bool:
        """Unavailable until the heater reports errors at all.

        Older firmware never sends the errors list. Showing "OK" for a heater
        that cannot report a fault would be a false all-clear.
        """
        return self._attr_available and self._seen

    def update_from_errors(self, errors: list[dict[str, str]]) -> None:
        self._attr_is_on = bool(errors)
        self._attr_extra_state_attributes = {
            "message": error_summary(errors),
            "codes": [e["code"] for e in errors],
            "messages": [e["message"] for e in errors],
        }
        self._seen = True


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities,
) -> None:
    device_id = entry.data[CONF_DEVICE_ID]
    device_name = entry.data.get("device_name") or "Cala Water Heater"

    binaries = [
        CalaBinarySensor(device_id, device_name, key, name)
        for key, name in BINARY_FIELDS.items()
    ]

    # boost_services flips this optimistically when the device accepts a command
    boost = next((b for b in binaries if b._key == "boost_mode_on"), None)
    if boost is not None:
        hass.data.setdefault(DOMAIN, {}).setdefault("boost_entities", {})[
            device_id
        ] = boost

    error_sensor = CalaErrorBinarySensor(device_id, device_name)
    error_notifier = ErrorNotifier(device_id, device_name)

    async_add_entities([*binaries, error_sensor])

    @callback
    def _on_payload(payload: dict[str, Any]) -> None:
        for b in binaries:
            try:
                b.update_from_payload(payload)
                write_state_if_added(b)
            except Exception:
                _LOGGER.exception("Error updating binary sensor %s", b._key)
        try:
            errors = parse_errors(payload)
            if errors is not None:
                error_sensor.update_from_errors(errors)
                write_state_if_added(error_sensor)
                call = error_notifier.update(errors)
                if call is not None:
                    service, data = call
                    hass.async_create_task(
                        hass.services.async_call(
                            "persistent_notification", service, data
                        )
                    )
        except Exception:
            _LOGGER.exception("Error updating the error sensor for %s", device_id)

    @callback
    def _on_availability(available: bool) -> None:
        for b in [*binaries, error_sensor]:
            b._attr_available = available
            write_state_if_added(b)

    entry.async_on_unload(
        async_dispatcher_connect(
            hass, SIGNAL_PAYLOAD.format(entry_id=entry.entry_id), _on_payload
        )
    )
    entry.async_on_unload(
        async_dispatcher_connect(
            hass,
            SIGNAL_AVAILABILITY.format(entry_id=entry.entry_id),
            _on_availability,
        )
    )
