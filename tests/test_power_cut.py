# Added by Minordomo, 2026: tests for a power cut
"""Test a power cut: Home Assistant starts with the states it saved before the change.

«Me voy» (away) asked and the power cut once armed: Alarmo starts armed away.
Cut during its exit delay: the arming resumes, with a whole exit delay, and
Alarmo then arms away. What was on disk is all the next start has: here, the
saved storage in a Home Assistant whose own last states are older.
"""

from typing import Any
from datetime import timedelta

import pytest
from homeassistant.core import State
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import mock_restore_cache

from tests.helpers import (
    advance_time,
    cleanup_timers,
    assert_alarm_state,
    setup_alarmo_entry,
    patch_alarmo_integration_dependencies,
)
from tests.factories import AreaFactory, SensorFactory

ALARM_ENTITY = "alarm_control_panel.test_area_1"
WINDOW = "binary_sensor.generic_area_1_window_sensor"
KEY = "alarmo.last_states"
EXIT_TIME = 10


@pytest.fixture(autouse=True)
def expected_lingering_timers():
    """Fix expected lingering timers for tests."""
    return True


async def _start(hass: Any, window: str = "off") -> Any:
    area = AreaFactory.create_area(
        area_id="area_1", modes=["armed_away"], armed_away_exit_time=EXIT_TIME
    )
    sensors = [SensorFactory.create_window_sensor(WINDOW, use_exit_delay=False)]
    storage, entry = setup_alarmo_entry(
        hass, areas=[area], sensors=sensors, entry_id="test_power_cut"
    )
    hass.states.async_set(WINDOW, window)
    with patch_alarmo_integration_dependencies(storage):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry


async def _call(hass: Any, service: str, **data: Any) -> None:
    await hass.services.async_call(
        "alarmo",
        service,
        {"entity_id": ALARM_ENTITY, "code": "1234", **data},
        blocking=True,
    )
    await advance_time(hass, 0)


async def _saved(hass: Any, hass_storage: dict) -> dict:
    """Return what is on disk now, with nothing else saved, as a cut leaves it."""
    await cleanup_timers(hass)
    return hass_storage[KEY]["data"]["area_1"]


def _cut(hass: Any, hass_storage: dict, home_assistants: str, **kept: Any) -> None:
    """Leave on disk an older state of Home Assistant's and a newer one of Alarmo's."""
    now = dt_util.utcnow()
    before = State(
        ALARM_ENTITY, home_assistants, last_updated=now - timedelta(minutes=5)
    )
    mock_restore_cache(hass, [before])
    state = State(ALARM_ENTITY, kept["state"], kept.get("attributes"), last_updated=now)
    hass_storage[KEY] = {
        "version": 1,
        "minor_version": 1,
        "key": KEY,
        "data": {
            "area_1": {"state": dict(state.as_dict()), "extra": kept.get("extra", {})}
        },
    }


async def test_each_change_is_on_disk_at_once(
    hass: Any, hass_storage: dict, enable_custom_integrations: Any
) -> None:
    """Arming, armed and disarmed are each saved as they happen."""
    await _start(hass, window="on")
    await _call(hass, "arm", mode="away", force=True)
    leaving = hass_storage[KEY]["data"]["area_1"]
    await advance_time(hass, EXIT_TIME + 1)
    await advance_time(hass, 0)
    armed = hass_storage[KEY]["data"]["area_1"]
    await _call(hass, "disarm")
    disarmed = await _saved(hass, hass_storage)

    assert leaving["state"]["state"] == "arming"
    assert leaving["state"]["attributes"]["arm_mode"] == "armed_away"
    assert leaving["extra"] == {"revert_state": "disarmed", "force": [WINDOW]}
    assert armed["state"]["state"] == "armed_away"
    assert armed["state"]["attributes"]["bypassed_sensors"] == [WINDOW]
    assert disarmed["state"]["state"] == "disarmed"


async def test_a_cut_after_arming_starts_armed(
    hass: Any, hass_storage: dict, enable_custom_integrations: Any
) -> None:
    """«Me voy», armed, and a cut before Home Assistant saved it: armed away."""
    _cut(
        hass,
        hass_storage,
        "disarmed",
        state="armed_away",
        attributes={"arm_mode": "armed_away", "changed_by": "Ana"},
    )
    await _start(hass)

    assert_alarm_state(hass, ALARM_ENTITY, "armed_away")
    assert hass.states.get(ALARM_ENTITY).attributes["changed_by"] == "Ana"
    await cleanup_timers(hass)


async def test_a_cut_while_leaving_resumes_the_arming(
    hass: Any, hass_storage: dict, enable_custom_integrations: Any
) -> None:
    """«Me voy» cut in its exit delay: it leaves again, and arms past what it forced."""
    _cut(
        hass,
        hass_storage,
        "disarmed",
        state="arming",
        attributes={"arm_mode": "armed_away"},
        extra={"revert_state": "disarmed", "force": [WINDOW]},
    )
    await _start(hass, window="on")
    assert_alarm_state(hass, ALARM_ENTITY, "arming")
    await advance_time(hass, EXIT_TIME + 1)

    assert_alarm_state(hass, ALARM_ENTITY, "armed_away")
    assert hass.states.get(ALARM_ENTITY).attributes["bypassed_sensors"] == [WINDOW]
    await cleanup_timers(hass)


async def test_a_cut_after_disarming_starts_disarmed(
    hass: Any, hass_storage: dict, enable_custom_integrations: Any
) -> None:
    """Disarmed and a cut: no alarm goes off at home."""
    _cut(hass, hass_storage, "armed_away", state="disarmed")
    await _start(hass)

    assert_alarm_state(hass, ALARM_ENTITY, "disarmed")
    await cleanup_timers(hass)


async def test_a_state_home_assistant_saved_later_wins(
    hass: Any, hass_storage: dict, enable_custom_integrations: Any
) -> None:
    """An Alarmo that kept nothing here ran since: its state is the last."""
    _cut(hass, hass_storage, "disarmed", state="armed_away")
    later = dt_util.utcnow() + timedelta(minutes=5)
    mock_restore_cache(hass, [State(ALARM_ENTITY, "disarmed", last_updated=later)])
    await _start(hass)

    assert_alarm_state(hass, ALARM_ENTITY, "disarmed")
    await cleanup_timers(hass)
