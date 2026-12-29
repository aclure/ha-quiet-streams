"""What the card asks for."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN, QUALITIES
from .manager import NotProtectCamera, Stream, StreamManager

CAMERA = {
    vol.Required("entity_id"): cv.entity_domain("camera"),
    # Without a quality: the stream that Home Assistant's own player uses
    vol.Optional("quality"): vol.In(QUALITIES[:3]),
}


@callback
def async_register(hass: HomeAssistant) -> None:
    """Register the commands."""
    websocket_api.async_register_command(hass, ws_watch)
    websocket_api.async_register_command(hass, ws_offer)


def _find(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> tuple[StreamManager, Stream]:
    """The stream that was asked for, if this user may see the camera."""
    if not connection.user.permissions.check_entity(msg["entity_id"], POLICY_READ):
        raise Unauthorized(entity_id=msg["entity_id"])
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise NotProtectCamera("Quiet Streams is not set up")
    manager: StreamManager = entries[0].runtime_data
    return manager, manager.resolve(msg["entity_id"], msg.get("quality"))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/watch", **CAMERA})
@websocket_api.async_response
async def ws_watch(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Keep a stream open for as long as this subscription lasts.

    It also ends when the browser is closed or loses its connection, so no
    stream is left open by accident.
    """
    try:
        manager, stream = _find(hass, connection, msg)
    except NotProtectCamera as err:
        connection.send_error(msg["id"], "not_supported", str(err))
        return
    release = manager.hold(stream)
    connection.subscriptions[msg["id"]] = release
    try:
        await manager.async_open(stream)
    except HomeAssistantError as err:
        connection.subscriptions.pop(msg["id"], None)
        release()
        connection.send_error(msg["id"], "open_failed", str(err))
        return
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/offer",
        vol.Required("offer"): vol.All(str, vol.Length(min=10, max=60000)),
        **CAMERA,
    }
)
@websocket_api.async_response
async def ws_offer(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Start low delay video for a stream that is being watched."""
    try:
        manager, stream = _find(hass, connection, msg)
        if not manager.is_held(stream):
            connection.send_error(msg["id"], "not_watching", "Watch the camera first")
            return
        answer = await manager.async_answer(stream, msg["offer"])
    except HomeAssistantError as err:
        if isinstance(err, Unauthorized):
            raise
        connection.send_error(msg["id"], "offer_failed", str(err))
        return
    connection.send_result(msg["id"], {"answer": answer})
