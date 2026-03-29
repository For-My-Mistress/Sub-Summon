"""Button entities for Sub Summon."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity  # type: ignore
from homeassistant.config_entries import ConfigEntry  # type: ignore
from homeassistant.core import HomeAssistant  # type: ignore
from homeassistant.helpers.entity_platform import AddEntitiesCallback  # type: ignore

from .entity import subSummonEntity
from .runtime import subSummonRuntime


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry[subSummonRuntime],
    async_add_entities: AddEntitiesCallback,
) -> None:
    # Expose manual controls so the summon flow can be tested without external callers
    runtime = entry.runtime_data
    async_add_entities(
        [
            TestActionsButton(runtime),
            AcknowledgeButton(runtime),
            ClearWatchedEmergenciesButton(runtime),
        ]
    )


class TestActionsButton(subSummonEntity, ButtonEntity):
    """Run a test summon."""

    def __init__(self, runtime: subSummonRuntime) -> None:
        super().__init__(runtime, "test_actions", "Test Actions")

    async def async_press(self) -> None:
        # Run the configured actions without creating a real summon record
        await self.runtime.async_test_actions()


class AcknowledgeButton(subSummonEntity, ButtonEntity):
    """Acknowledge all outstanding summons."""

    def __init__(self, runtime: subSummonRuntime) -> None:
        super().__init__(runtime, "acknowledge", "Acknowledge")

    async def async_press(self) -> None:
        # Clear the full outstanding set so dashboard acknowledgments also resolve watched emergencies
        await self.runtime.async_acknowledge_all(acknowledged_by="button", source="button")


class ClearWatchedEmergenciesButton(subSummonEntity, ButtonEntity):
    """Clear watched emergency events."""

    def __init__(self, runtime: subSummonRuntime) -> None:
        super().__init__(runtime, "clear_watched_emergencies", "Clear Watched Emergencies")

    async def async_press(self) -> None:
        # Stop watching all emergency receipts and cancel their Pushover retry loops
        await self.runtime.async_clear_watched_events()
