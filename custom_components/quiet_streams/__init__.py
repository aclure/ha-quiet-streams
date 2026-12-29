"""Quiet Streams: UniFi Protect cameras stream only while someone is watching."""

from __future__ import annotations

from pathlib import Path

import voluptuous as vol

from homeassistant.components.camera import DOMAIN as CAMERA_DOMAIN
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ENTITY_ID, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .const import DOMAIN, QUALITIES
from .manager import StreamManager
from .websocket import async_register

type QuietStreamsEntry = ConfigEntry[StreamManager]

PLATFORMS = [Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
CARD = "quiet-camera-card.js"

OPEN_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTITY_ID): cv.entities_domain(CAMERA_DOMAIN),
        vol.Optional("minutes", default=5): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=120)
        ),
        vol.Optional("quality"): vol.In(QUALITIES[:3]),
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Offer the card, the commands it uses and the action."""
    integration = await async_get_integration(hass, DOMAIN)
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                f"/{DOMAIN}/{CARD}",
                str(Path(__file__).parent / "frontend" / CARD),
                False,
            )
        ]
    )
    add_extra_js_url(hass, f"/{DOMAIN}/{CARD}?v={integration.version}")
    async_register(hass)

    async def open_stream(call: ServiceCall) -> None:
        """Open streams for a while, for automations and other programs."""
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            raise ServiceValidationError("Quiet Streams is not set up")
        manager: StreamManager = entries[0].runtime_data
        for entity_id in call.data[ATTR_ENTITY_ID]:
            stream = manager.resolve(entity_id, call.data.get("quality"))
            release = manager.hold(stream)
            try:
                await manager.async_open(stream)
            except BaseException:
                release()
                raise

            @callback
            def over(_now, release=release) -> None:
                release()

            async_call_later(hass, call.data["minutes"] * 60, over)

    hass.services.async_register(DOMAIN, "open", open_stream, OPEN_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: QuietStreamsEntry) -> bool:
    """Start watching over the streams."""
    manager = StreamManager(hass, dict(entry.options))
    await manager.async_start()
    entry.runtime_data = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def started(_hass: HomeAssistant) -> None:
        await manager.async_sweep()

    entry.async_on_unload(async_at_started(hass, started))

    async def stop(_event: Event) -> None:
        await manager.async_stop()

    entry.async_on_unload(hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, stop))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: QuietStreamsEntry) -> bool:
    """Close our streams and stop."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.async_stop()
    return True
