# Added by Minordomo, 2026: tests for what an unload of Alarmo leaves behind
"""Test that unloading Alarmo, alone or in a reload, disconnects all of it.

Each load connects its handlers and entities to the dispatcher, the bus and
timers. Whatever an unload leaves connected runs next to the next load: one
more event per reload, and an old handler looking up areas that are gone.
"""

import logging
from typing import Any

import pytest
from homeassistant.helpers.dispatcher import DATA_DISPATCHER
from pytest_homeassistant_custom_component.common import async_capture_events

from tests.helpers import (
    advance_time,
    cleanup_timers,
    assert_alarm_state,
    setup_alarmo_entry,
    patch_alarmo_integration_dependencies,
)
from tests.factories import AreaFactory, SensorFactory

ALARM_ENTITY = "alarm_control_panel.test_area_1"
DOOR = "binary_sensor.front_door"
WINDOW = "binary_sensor.window"
DELAY_ON = 5


@pytest.fixture(autouse=True)
def expected_lingering_timers():
    """Fix expected lingering timers for tests."""
    return True


def _area(area_id: str = "area_1") -> dict:
    return AreaFactory.create_area(
        area_id=area_id, name=f"Test {area_id}", modes=["armed_away"]
    )


def _alarmo_listeners(hass: Any) -> dict[str, int]:
    return {
        signal: len(targets)
        for signal, targets in hass.data.get(DATA_DISPATCHER, {}).items()
        if str(signal).startswith("alarmo")
    }


def _errors(caplog: Any) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]


async def _start(hass: Any, entry: Any) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _arm_away(hass: Any) -> None:
    await hass.services.async_call(
        "alarmo",
        "arm",
        {"entity_id": ALARM_ENTITY, "code": "1234", "mode": "away"},
        blocking=True,
    )
    await hass.async_block_till_done()


async def _armed_then_unloaded(hass: Any, entry: Any, caplog: Any, door: str) -> None:
    """Armed away, the door set as given, then Alarmo unloaded."""
    await _start(hass, entry)
    await _arm_away(hass)
    await advance_time(hass, 11)
    assert_alarm_state(hass, ALARM_ENTITY, "armed_away")
    hass.states.async_set(DOOR, door)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    caplog.clear()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reloads",
    [
        pytest.param(0, id="no-reload"),
        pytest.param(1, id="one-reload"),
        pytest.param(2, id="two-reloads"),
    ],
)
async def test_a_refused_arming_fires_one_event_after_reloads(
    hass: Any, enable_custom_integrations: Any, reloads: int
) -> None:
    """A refused arming fires alarmo_failed_to_arm once, however many reloads."""
    sensor = SensorFactory.create_window_sensor(entity_id=WINDOW, use_exit_delay=False)
    storage, entry = setup_alarmo_entry(
        hass, areas=[_area()], sensors=[sensor], entry_id="test_reload_events"
    )
    failed = async_capture_events(hass, "alarmo_failed_to_arm")
    hass.states.async_set(WINDOW, "on")
    with patch_alarmo_integration_dependencies(storage):
        await _start(hass, entry)
        for _ in range(reloads):
            assert await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()

        await _arm_away(hass)
        assert_alarm_state(hass, ALARM_ENTITY, "disarmed")
        assert [event.data["sensors"] for event in failed] == [[WINDOW]]
        await cleanup_timers(hass)


@pytest.mark.asyncio
async def test_an_unload_leaves_no_alarmo_listener(
    hass: Any, enable_custom_integrations: Any
) -> None:
    """The handlers, the areas, the master and the platform all disconnect."""
    sensors = [
        SensorFactory.create_door_sensor(entity_id=DOOR, area="area_1"),
        SensorFactory.create_window_sensor(entity_id=WINDOW, area="area_2"),
    ]
    storage, entry = setup_alarmo_entry(
        hass,
        areas=[_area("area_1"), _area("area_2")],
        sensors=sensors,
        entry_id="test_reload_listeners",
        master_enabled=True,
    )
    with patch_alarmo_integration_dependencies(storage):
        await _start(hass, entry)
        assert hass.data["alarmo"]["master"] is not None
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()

        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        assert _alarmo_listeners(hass) == {}


@pytest.mark.asyncio
async def test_after_an_unload_a_sensor_change_raises_nothing(
    hass: Any, enable_custom_integrations: Any, caplog: Any
) -> None:
    """The old sensor handler no longer looks up an area that is gone."""
    sensor = SensorFactory.create_door_sensor(entity_id=DOOR, use_exit_delay=False)
    storage, entry = setup_alarmo_entry(
        hass, areas=[_area()], sensors=[sensor], entry_id="test_reload_sensor"
    )
    hass.states.async_set(DOOR, "off")
    with patch_alarmo_integration_dependencies(storage):
        await _armed_then_unloaded(hass, entry, caplog, door="off")

        hass.states.async_set(DOOR, "on")
        await hass.async_block_till_done()
        assert _errors(caplog) == []


@pytest.mark.asyncio
async def test_after_an_unload_a_pending_delay_on_timer_raises_nothing(
    hass: Any, enable_custom_integrations: Any, caplog: Any
) -> None:
    """A delay_on timer started before the unload is cancelled with it."""
    sensor = SensorFactory.create_door_sensor(
        entity_id=DOOR, use_exit_delay=False, delay_on=DELAY_ON
    )
    storage, entry = setup_alarmo_entry(
        hass, areas=[_area()], sensors=[sensor], entry_id="test_reload_timer"
    )
    hass.states.async_set(DOOR, "off")
    with patch_alarmo_integration_dependencies(storage):
        await _armed_then_unloaded(hass, entry, caplog, door="on")

        await advance_time(hass, DELAY_ON + 1)
        assert _errors(caplog) == []
