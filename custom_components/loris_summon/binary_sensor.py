"""Binary sensors for Sub Summon."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity  # type: ignore
from homeassistant.config_entries import ConfigEntry  # type: ignore
from homeassistant.core import HomeAssistant  # type: ignore
from homeassistant.helpers.entity_platform import AddEntitiesCallback  # type: ignore

from .const import (
    ATTR_COOLDOWN_UNTIL,
    ATTR_EVENT_ID,
    ATTR_MESSAGE,
    ATTR_NEXT_REMINDER_AT,
    ATTR_PENDING_ACK,
    ATTR_RATE_LIMITED_UNTIL,
    ATTR_REMINDER_COUNT,
    ATTR_SOURCE,
)
from .entity import subSummonEntity
from .runtime import subSummonRuntime


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry[subSummonRuntime],
    async_add_entities: AddEntitiesCallback,
) -> None:
    # Expose pending summon state so users can see whether acknowledgment is still needed
    runtime = entry.runtime_data
    async_add_entities([PendingAcknowledgmentBinarySensor(runtime)])


class PendingAcknowledgmentBinarySensor(subSummonEntity, BinarySensorEntity):
    """Show whether a summon still needs acknowledgment."""

    def __init__(self, runtime: subSummonRuntime) -> None:
        super().__init__(runtime, "pending_ack", "Pending Acknowledgment")

    @property
    def is_on(self) -> bool:
        # Mirror the runtime pending flag directly because only one summon can be active
        return bool(self._summary.get(ATTR_PENDING_ACK))

    @property
    def extra_state_attributes(self) -> dict:
        # Include active summon context so the binary sensor is useful on its own
        active = self._active_event or {}
        return {
            ATTR_EVENT_ID: active.get(ATTR_EVENT_ID),
            ATTR_MESSAGE: active.get(ATTR_MESSAGE),
            ATTR_NEXT_REMINDER_AT: active.get(ATTR_NEXT_REMINDER_AT),
            ATTR_SOURCE: active.get(ATTR_SOURCE),
            ATTR_REMINDER_COUNT: active.get(ATTR_REMINDER_COUNT, 0),
            ATTR_COOLDOWN_UNTIL: self._summary.get(ATTR_COOLDOWN_UNTIL),
            ATTR_RATE_LIMITED_UNTIL: self._summary.get(ATTR_RATE_LIMITED_UNTIL),
        }
