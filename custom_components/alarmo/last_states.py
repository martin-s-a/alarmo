# Added by Minordomo, 2026: each panel's state kept on every change
"""Each panel's last state, saved as it changes."""

from typing import Any

from homeassistant.core import State, HomeAssistant, callback
from homeassistant.helpers.storage import Store

from . import const

DATA_LAST_STATES = f"{const.DOMAIN}_last_states"
STORAGE_KEY = f"{const.DOMAIN}.last_states"
STORAGE_VERSION = 1


class LastStates:
    """The last state of each panel, by area id, or `master`."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize with nothing kept."""
        self._store: Store[dict[str, dict[str, Any]]] = Store(
            hass, STORAGE_VERSION, STORAGE_KEY, atomic_writes=True
        )
        self._kept: dict[str, dict[str, Any]] = {}

    async def async_load(self) -> None:
        """Load what the last run kept."""
        self._kept = await self._store.async_load() or {}

    def get(self, panel: str) -> tuple[State | None, dict[str, Any]]:
        """Return a panel's last state and its extra data."""
        kept = self._kept.get(panel)
        if not kept:
            return None, {}
        return State.from_dict(kept["state"]), kept["extra"]

    @callback
    def async_keep(self, panel: str, state: State, extra: dict[str, Any]) -> None:
        """Save a panel's state at once, unless it is the one kept."""
        last, last_extra = self.get(panel)
        if last == state and last_extra == extra:
            return
        self._kept[panel] = {"state": dict(state.as_dict()), "extra": extra}
        self._store.async_delay_save(lambda: self._kept, 0)

    @callback
    def async_forget(self, panel: str) -> None:
        """Forget a removed panel."""
        if self._kept.pop(panel, None):
            self._store.async_delay_save(lambda: self._kept, 0)

    async def async_delete(self) -> None:
        """Forget every panel."""
        self._kept = {}
        await self._store.async_remove()


async def async_get_last_states(hass: HomeAssistant) -> LastStates:
    """Return the panels' last states, loaded once per run."""
    if DATA_LAST_STATES not in hass.data:
        last_states = LastStates(hass)
        await last_states.async_load()
        hass.data[DATA_LAST_STATES] = last_states
    return hass.data[DATA_LAST_STATES]
