# Added by Minordomo, 2026: tests for an arming cut by a restart
"""Test an arming that a Home Assistant restart or an Alarmo reload cuts.

The arming keeps across it the state it began in and the sensors force covered
at the request. Refused at the end of its exit delay, a change of mode then
goes back to its first mode, as it does without a restart, and force covers
what it covered at the request, never more.

The sensor config is loaded only after the resumed arming starts, so whatever
is not ready is found at the end of the exit delay, not at once.
"""

from typing import Any

import pytest
from homeassistant.core import State
from pytest_homeassistant_custom_component.common import (
    async_capture_events,
    mock_restore_cache_with_extra_data,
)

from tests.helpers import (
    advance_time,
    cleanup_timers,
    assert_alarm_state,
    setup_alarmo_entry,
    patch_alarmo_integration_dependencies,
)
from tests.factories import AreaFactory, SensorFactory

ALARM_ENTITY = "alarm_control_panel.test_area_1"
INNER_DOOR = "binary_sensor.generic_area_1_door_sensor"
WINDOW = "binary_sensor.generic_area_1_window_sensor"
EXIT_TIME = 10
ARMING_AWAY = State(ALARM_ENTITY, "arming", {"arm_mode": "armed_away"})


@pytest.fixture(autouse=True)
def expected_lingering_timers():
    """Fix expected lingering timers for tests."""
    return True


async def _setup(hass: Any):
    area = AreaFactory.create_area(
        area_id="area_1",
        modes=["armed_night", "armed_away"],
        armed_night_enabled=True,
        armed_away_exit_time=EXIT_TIME,
        code_mode_change_required=False,
    )
    sensors = [
        SensorFactory.create_door_sensor(entity_id=INNER_DOOR, modes=["armed_away"]),
        SensorFactory.create_window_sensor(entity_id=WINDOW, use_exit_delay=False),
    ]
    return setup_alarmo_entry(
        hass, areas=[area], sensors=sensors, entry_id="test_restart_change_of_mode"
    )


async def _set(hass: Any, entity_id: str, state: str) -> None:
    hass.states.async_set(entity_id, state)
    await hass.async_block_till_done()


async def _start(hass: Any, entry: Any, window: str = "off", door: str = "off") -> None:
    await _set(hass, WINDOW, window)
    await _set(hass, INNER_DOOR, door)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _arm(hass: Any, mode: str, force: bool = False) -> None:
    await hass.services.async_call(
        "alarmo",
        "arm",
        {"entity_id": ALARM_ENTITY, "code": "1234", "mode": mode, "force": force},
        blocking=True,
    )
    await hass.async_block_till_done()


async def _away_past_the_open_window(hass: Any, entry: Any) -> None:
    """From disarmed, away with force past the open window."""
    await _start(hass, entry, window="on")
    await _arm(hass, "away", force=True)
    assert_alarm_state(hass, ALARM_ENTITY, "arming")


async def _night_to_away(hass: Any, entry: Any) -> None:
    """Night, then a change to away."""
    await _start(hass, entry)
    await _arm(hass, "night")
    assert_alarm_state(hass, ALARM_ENTITY, "armed_night")
    await _arm(hass, "away")
    assert_alarm_state(hass, ALARM_ENTITY, "arming")


async def _reload(hass: Any, entry: Any) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert_alarm_state(hass, ALARM_ENTITY, "arming")


def _bypassed(hass: Any) -> list[str]:
    return hass.states.get(ALARM_ENTITY).attributes.get("bypassed_sensors") or []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("arming", "saved"),
    [
        (_away_past_the_open_window, {"revert_state": "disarmed", "force": [WINDOW]}),
        (_night_to_away, {"revert_state": "armed_night", "force": False}),
    ],
)
async def test_an_arming_is_saved_with_the_state_it_began_in_and_what_force_covers(
    hass: Any, enable_custom_integrations: Any, arming: Any, saved: dict
) -> None:
    """An arming is saved for a restart with its first state and force."""
    storage, entry = await _setup(hass)
    with patch_alarmo_integration_dependencies(storage):
        await arming(hass, entry)

        area = hass.data["alarmo"]["areas"]["area_1"]
        assert area.extra_restore_state_data.as_dict() == saved
        await cleanup_timers(hass)


@pytest.mark.asyncio
async def test_force_cut_by_a_reload_still_arms_past_the_window_it_covered(
    hass: Any, enable_custom_integrations: Any
) -> None:
    """«Activar igualmente» means the same once the arming resumes."""
    storage, entry = await _setup(hass)
    with patch_alarmo_integration_dependencies(storage):
        await _away_past_the_open_window(hass, entry)

        await _reload(hass, entry)
        await advance_time(hass, EXIT_TIME + 1)
        assert_alarm_state(hass, ALARM_ENTITY, "armed_away")
        assert _bypassed(hass) == [WINDOW]
        await cleanup_timers(hass)


@pytest.mark.asyncio
async def test_force_cut_by_a_reload_covers_no_door_opened_while_leaving(
    hass: Any, enable_custom_integrations: Any
) -> None:
    """Force is not taken again on resuming: a door opened since refuses it."""
    storage, entry = await _setup(hass)
    failed = async_capture_events(hass, "alarmo_failed_to_arm")
    with patch_alarmo_integration_dependencies(storage):
        await _away_past_the_open_window(hass, entry)
        await _set(hass, INNER_DOOR, "on")

        await _reload(hass, entry)
        await advance_time(hass, EXIT_TIME + 1)
        assert_alarm_state(hass, ALARM_ENTITY, "disarmed")
        assert [event.data["sensors"] for event in failed] == [[INNER_DOOR]]
        await cleanup_timers(hass)


@pytest.mark.asyncio
async def test_a_change_of_mode_cut_by_a_reload_and_refused_goes_back_to_night(
    hass: Any, enable_custom_integrations: Any
) -> None:
    """A door open at the end of a resumed change: back to night, not off."""
    storage, entry = await _setup(hass)
    failed = async_capture_events(hass, "alarmo_failed_to_arm")
    with patch_alarmo_integration_dependencies(storage):
        await _night_to_away(hass, entry)
        await _set(hass, INNER_DOOR, "on")

        await _reload(hass, entry)
        await advance_time(hass, EXIT_TIME + 1)
        assert_alarm_state(hass, ALARM_ENTITY, "armed_night")
        assert [event.data["sensors"] for event in failed] == [[INNER_DOOR]]
        await cleanup_timers(hass)


@pytest.mark.asyncio
async def test_force_restored_after_a_restart_arms_past_the_window_it_covered(
    hass: Any, enable_custom_integrations: Any
) -> None:
    """An arming restored with its force arms past the window it covered."""
    storage, entry = await _setup(hass)
    mock_restore_cache_with_extra_data(
        hass, [(ARMING_AWAY, {"revert_state": "disarmed", "force": [WINDOW]})]
    )
    with patch_alarmo_integration_dependencies(storage):
        await _start(hass, entry, window="on")
        assert_alarm_state(hass, ALARM_ENTITY, "arming")

        await advance_time(hass, EXIT_TIME + 1)
        assert_alarm_state(hass, ALARM_ENTITY, "armed_away")
        assert _bypassed(hass) == [WINDOW]
        await cleanup_timers(hass)


@pytest.mark.asyncio
async def test_a_change_of_mode_restored_after_a_restart_and_refused_goes_back_to_night(
    hass: Any, enable_custom_integrations: Any
) -> None:
    """A change of mode restored and refused goes back to its first mode."""
    storage, entry = await _setup(hass)
    mock_restore_cache_with_extra_data(
        hass, [(ARMING_AWAY, {"revert_state": "armed_night", "force": False})]
    )
    failed = async_capture_events(hass, "alarmo_failed_to_arm")
    with patch_alarmo_integration_dependencies(storage):
        await _start(hass, entry, door="on")

        await advance_time(hass, EXIT_TIME + 1)
        assert_alarm_state(hass, ALARM_ENTITY, "armed_night")
        assert [event.data["sensors"] for event in failed] == [[INNER_DOOR]]
        await cleanup_timers(hass)
