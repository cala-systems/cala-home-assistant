"""Heater errors: parsing the state payload, the problem sensor, notifications."""

import pytest

from cala.binary_sensor import CalaErrorBinarySensor
from cala.errors import ErrorNotifier, error_summary, parse_errors

from homeassistant.components.binary_sensor import BinarySensorDeviceClass

LEAK = {"code": "L_24_16", "message": "Floor Leak Detected"}
COMPRESSOR = {"code": "H_13_5", "message": "Compressor Overcurrent Detected"}


# Firmware that predates error reporting sends no "errors" key. That must read
# as "unknown", never as "no errors".
def test_payload_without_errors_key_reports_nothing():
    assert parse_errors({"top_c": 50.0}) is None
    assert parse_errors({"errors": "L_24_16"}) is None


def test_empty_list_means_no_errors():
    assert parse_errors({"errors": []}) == []


def test_parses_code_and_message():
    assert parse_errors({"errors": [LEAK, COMPRESSOR]}) == [LEAK, COMPRESSOR]


def test_skips_malformed_entries_and_duplicates():
    payload = {"errors": ["L_24_16", {"message": "no code"}, {"code": " "}, LEAK, LEAK]}
    assert parse_errors(payload) == [LEAK]


def test_missing_message_falls_back_to_the_code():
    assert parse_errors({"errors": [{"code": "S_4_1"}]}) == [
        {"code": "S_4_1", "message": "S_4_1"}
    ]


# Same wording as the heater's main screen.
def test_summary_matches_the_heater_screen():
    assert error_summary([]) is None
    assert error_summary([LEAK]) == "L_24_16: Floor Leak Detected"
    assert error_summary([COMPRESSOR, LEAK]) == "H_13_5, L_24_16: Multiple errors occurred"


@pytest.fixture
def sensor():
    return CalaErrorBinarySensor("dev1", "Cala")


def test_error_sensor_is_a_problem_sensor(sensor):
    assert sensor._attr_unique_id == "cala_dev1_error"
    assert sensor._attr_name == "Cala Error"
    assert sensor._attr_device_class is BinarySensorDeviceClass.PROBLEM


def test_error_sensor_unavailable_until_errors_are_reported(sensor):
    assert sensor.available is False
    sensor.update_from_errors([])
    assert sensor.available is True
    assert sensor._attr_is_on is False


def test_error_sensor_turns_on_with_codes_and_messages(sensor):
    sensor.update_from_errors([LEAK])
    assert sensor._attr_is_on is True
    assert sensor._attr_extra_state_attributes == {
        "message": "L_24_16: Floor Leak Detected",
        "codes": ["L_24_16"],
        "messages": ["Floor Leak Detected"],
    }


def test_error_sensor_clears(sensor):
    sensor.update_from_errors([LEAK])
    sensor.update_from_errors([])
    assert sensor._attr_is_on is False
    assert sensor._attr_extra_state_attributes["codes"] == []
    assert sensor._attr_extra_state_attributes["message"] is None


def test_error_sensor_follows_device_availability(sensor):
    sensor.update_from_errors([])
    sensor._attr_available = False
    assert sensor.available is False


@pytest.fixture
def notifier():
    return ErrorNotifier("dev1", "Cala")


def test_no_notification_while_healthy(notifier):
    assert notifier.update([]) is None
    assert notifier.update([]) is None


def test_new_error_creates_a_notification(notifier):
    service, data = notifier.update([LEAK])
    assert service == "create"
    assert data == {
        "title": "Cala: error",
        "message": "Floor Leak Detected (L_24_16)",
        "notification_id": "cala_error_dev1",
    }


# The heater repeats its state every minute; a standing fault notifies once.
def test_unchanged_error_does_not_notify_again(notifier):
    notifier.update([LEAK])
    assert notifier.update([LEAK]) is None


def test_changed_errors_replace_the_notification(notifier):
    notifier.update([LEAK])
    service, data = notifier.update([LEAK, COMPRESSOR])
    assert service == "create"
    assert data["notification_id"] == "cala_error_dev1"
    assert data["message"] == (
        "- Floor Leak Detected (L_24_16)\n- Compressor Overcurrent Detected (H_13_5)"
    )


def test_cleared_errors_dismiss_the_notification(notifier):
    notifier.update([LEAK])
    assert notifier.update([]) == ("dismiss", {"notification_id": "cala_error_dev1"})
    assert notifier.update([]) is None
