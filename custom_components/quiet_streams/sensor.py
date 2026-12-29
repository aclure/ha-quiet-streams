"""Shows how many camera streams are open."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import QuietStreamsEntry
from .const import SIGNAL_UPDATE


async def async_setup_entry(
    hass: HomeAssistant,
    entry: QuietStreamsEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensor."""
    async_add_entities([OpenStreams(entry)])


class OpenStreams(SensorEntity):
    """Number of open streams, with the cameras as attribute."""

    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_translation_key = "open_streams"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: QuietStreamsEntry) -> None:
        """Set the first value."""
        self._attr_unique_id = f"{entry.entry_id}_open_streams"
        self._manager = entry.runtime_data
        self._read()

    def _read(self) -> None:
        found = self._manager.open_streams()
        self._attr_native_value = sum(map(len, found.values()))
        self._attr_extra_state_attributes: dict[str, Any] = {"cameras": found}

    async def async_added_to_hass(self) -> None:
        """Follow changes."""
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_UPDATE, self._changed)
        )

    @callback
    def _changed(self) -> None:
        self._read()
        self.async_write_ha_state()
