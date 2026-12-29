"""Opens UniFi Protect streams while someone watches and closes them afterwards."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Callable
from datetime import timedelta
import logging
import re
from typing import Any, NamedTuple

import aiohttp

from homeassistant.components.camera import DOMAIN as CAMERA_DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store

from .const import (
    CONF_CLOSE_OTHERS,
    CONF_HIDE_REPAIRS,
    CONF_KEEP_OPEN,
    DOMAIN,
    LINGER,
    PAUSE,
    PROTECT,
    QUALITIES,
    SIGNAL_UPDATE,
    SWEEP_EVERY,
)

_LOGGER = logging.getLogger(__name__)


class Stream(NamedTuple):
    """One stream: which Protect console, which camera and which quality."""

    entry_id: str
    camera_id: str
    quality: str


class NotProtectCamera(HomeAssistantError):
    """The entity is not a UniFi Protect camera that can be used now."""


def _mac(value: str | None) -> str:
    return re.sub("[^0-9a-f]", "", (value or "").lower())


class StreamManager:
    """Knows who is watching what."""

    def __init__(self, hass: HomeAssistant, options: dict[str, Any]) -> None:
        """Set up empty state."""
        self.hass = hass
        self.options = options
        self._holders: dict[Stream, set[object]] = defaultdict(set)
        # Streams that this integration opened. Kept on disk, so that they are
        # still closed after Home Assistant was restarted in the middle.
        self._ours: set[Stream] = set()
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._timers: dict[Stream, asyncio.TimerHandle] = {}
        self._store: Store[dict[str, Any]] = Store(hass, 1, DOMAIN)
        self._unsub: Callable[[], None] | None = None

    async def async_start(self) -> None:
        """Load what was open and start the regular check."""
        data = await self._store.async_load() or {}
        self._ours = {Stream(*item) for item in data.get("ours", [])}
        self._unsub = async_track_time_interval(
            self.hass, self.async_sweep, timedelta(seconds=SWEEP_EVERY)
        )

    async def async_stop(self) -> None:
        """Close everything this integration opened."""
        if self._unsub:
            self._unsub()
            self._unsub = None
        for timer in self._timers.values():
            timer.cancel()
        self._timers.clear()
        self._holders.clear()
        await asyncio.gather(*(self._async_close(s) for s in list(self._ours)))

    # ---- finding cameras --------------------------------------------------

    def _api(self, entry_id: str) -> Any | None:
        """The Protect integration's own connection to the console."""
        entry = self.hass.config_entries.async_get_entry(entry_id)
        if (
            entry is None
            or entry.domain != PROTECT
            or entry.state is not ConfigEntryState.LOADED
        ):
            return None
        api = getattr(entry.runtime_data, "api", None)
        return api if api is not None and api.has_public_bootstrap else None

    def _entities(self) -> list[er.RegistryEntry]:
        return [
            entity
            for entity in er.async_get(self.hass).entities.values()
            if entity.platform == PROTECT
            and entity.domain == CAMERA_DOMAIN
            and entity.config_entry_id
            and not entity.disabled_by
        ]

    def resolve(self, entity_id: str, quality: str | None = None) -> Stream:
        """Which stream belongs to a camera entity.

        Without a quality it is the one that Home Assistant's own player uses.
        """
        entity = er.async_get(self.hass).async_get(entity_id)
        if (
            entity is None
            or entity.platform != PROTECT
            or entity.domain != CAMERA_DOMAIN
            or not entity.config_entry_id
        ):
            raise NotProtectCamera(f"{entity_id} is not a UniFi Protect camera")
        if (api := self._api(entity.config_entry_id)) is None:
            raise NotProtectCamera("UniFi Protect is not ready, or has no API key")
        # The unique id is the camera's address and its channel: 0 to 3.
        mac, _, channel = entity.unique_id.rpartition("_")
        own = QUALITIES[int(channel)] if channel in ("0", "1", "2", "3") else "high"
        if own == "package" or quality not in QUALITIES[:3]:
            quality = own
        for camera_id, camera in api.public_bootstrap.cameras.items():
            if _mac(camera.mac) == _mac(mac):
                return Stream(entity.config_entry_id, camera_id, quality)
        raise NotProtectCamera(f"UniFi Protect doesn't know {entity_id}")

    def _camera(self, stream: Stream) -> Any | None:
        api = self._api(stream.entry_id)
        return api.public_bootstrap.cameras.get(stream.camera_id) if api else None

    def url(self, stream: Stream) -> str | None:
        """The address of a stream, if it is open."""
        camera = self._camera(stream)
        if camera is None or camera.rtsps_streams is None:
            return None
        return camera.rtsps_streams.get_stream_url(stream.quality, srtp=False)

    def open_streams(self) -> dict[str, list[str]]:
        """All open streams by camera name, whoever opened them."""
        found: dict[str, list[str]] = {}
        for entry in self.hass.config_entries.async_entries(PROTECT):
            if (api := self._api(entry.entry_id)) is None:
                continue
            for camera in api.public_bootstrap.cameras.values():
                if (streams := camera.rtsps_streams) is None:
                    continue
                if active := streams.get_active_stream_qualities():
                    found[camera.display_name] = sorted(map(str, active))
        return found

    # ---- opening and closing ----------------------------------------------

    def is_held(self, stream: Stream) -> bool:
        """Whether anyone is watching."""
        return bool(self._holders.get(stream))

    @callback
    def hold(self, stream: Stream) -> Callable[[], None]:
        """Say that a stream is needed. Call the answer when it no longer is."""
        holder = object()
        self._holders[stream].add(holder)
        if timer := self._timers.pop(stream, None):
            timer.cancel()

        @callback
        def release() -> None:
            holders = self._holders.get(stream)
            if holders is None or holder not in holders:
                return
            holders.discard(holder)
            if holders:
                return
            self._holders.pop(stream, None)
            # A short wait, for someone who only reloads the page.
            self._timers[stream] = self.hass.loop.call_later(
                LINGER, self._linger_over, stream
            )

        return release

    @callback
    def _linger_over(self, stream: Stream) -> None:
        self._timers.pop(stream, None)
        self.hass.async_create_task(self._async_close(stream), "quiet_streams close")

    async def async_open(self, stream: Stream) -> str:
        """Open a stream if it is not open yet, and return its address."""
        async with self._locks[stream.camera_id]:
            if url := self.url(stream):
                return url
            if (api := self._api(stream.entry_id)) is None:
                raise HomeAssistantError("UniFi Protect is not ready")
            # Write it down first: if Home Assistant stops now, it is closed later.
            known = stream in self._ours
            self._ours.add(stream)
            await self._async_save()
            try:
                made = await api.create_camera_rtsps_streams(
                    stream.camera_id, [stream.quality]
                )
            except Exception as err:
                raise HomeAssistantError(f"Could not open the stream: {err}") from err
            try:
                # The answer may name only the new stream, so ask for all of them.
                await self._async_read(api, stream.camera_id)
            except Exception as err:  # noqa: BLE001 - the new stream is known anyway
                _LOGGER.debug("Could not read %s: %s", stream.camera_id, err)
            url = self.url(stream)
            if made is None or not url:
                if not known:
                    self._ours.discard(stream)
                    await self._async_save()
                raise HomeAssistantError("UniFi Protect did not open the stream")
            await self._async_refresh_entities(stream)
            return url

    async def _async_close(self, stream: Stream) -> None:
        """Close a stream that nobody needs, if this integration opened it."""
        async with self._locks[stream.camera_id]:
            if self.is_held(stream) or stream not in self._ours:
                return
            await self._async_delete(stream)

    async def _async_delete(self, stream: Stream) -> bool:
        await self._async_forget_player(stream)
        if (api := self._api(stream.entry_id)) is None:
            return False  # Tried again at the next check
        try:
            done = await api.delete_camera_rtsps_streams(
                stream.camera_id, [stream.quality]
            )
        except Exception as err:  # noqa: BLE001 - tried again at the next check
            _LOGGER.debug("Could not close %s: %s", stream, err)
            return False
        if not done:
            return False
        if stream in self._ours:
            self._ours.discard(stream)
            await self._async_save()
        await self._async_refresh_entities(stream)
        return True

    async def _async_read(self, api: Any, camera_id: str) -> Any | None:
        """Ask the console which streams of a camera are open."""
        streams = await api.get_camera_rtsps_streams(camera_id)
        camera = api.public_bootstrap.cameras.get(camera_id)
        if streams is not None and camera is not None:
            camera.rtsps_streams = streams
        return streams

    async def _async_save(self) -> None:
        await self._store.async_save({"ours": [list(s) for s in self._ours]})

    async def _async_refresh_entities(self, stream: Stream) -> None:
        """Tell the camera entities that the address changed."""
        async_dispatcher_send(self.hass, SIGNAL_UPDATE)
        component = self.hass.data.get(CAMERA_DOMAIN)
        camera = self._camera(stream)
        if component is None or camera is None:
            return
        for entry in self._entities():
            mac = entry.unique_id.rpartition("_")[0]
            if entry.config_entry_id != stream.entry_id or _mac(mac) != _mac(camera.mac):
                continue
            if (entity := component.get_entity(entry.entity_id)) is None:
                continue
            try:
                # Protect does not announce stream changes, so ask the entity to look.
                entity._async_public_camera_updated(None)  # noqa: SLF001
                source = await entity.stream_source()
                player = entity.stream
                if player is not None and (not source or player.source != source):
                    entity.stream = None
                    await player.stop()
            except Exception as err:  # noqa: BLE001 - never block opening or closing
                _LOGGER.warning("Could not refresh %s: %s", entry.entity_id, err)

    # ---- the regular check ------------------------------------------------

    async def async_sweep(self, _now: Any = None) -> None:
        """Close what was left open, and open what should stay open."""
        keep = set()
        for entity_id in self.options.get(CONF_KEEP_OPEN, []):
            try:
                stream = self.resolve(entity_id)
                keep.add(stream)
                if not self.url(stream):
                    await self.async_open(stream)
                    await asyncio.sleep(PAUSE)
            except HomeAssistantError as err:
                _LOGGER.debug("Could not keep %s open: %s", entity_id, err)
        for stream in list(self._ours):
            if stream not in keep and stream not in self._timers:
                await self._async_close(stream)
        if self.options.get(CONF_CLOSE_OTHERS):
            await self._async_close_others(keep)
        if self.options.get(CONF_HIDE_REPAIRS, True):
            self._hide_repairs()
        async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    async def _async_close_others(self, keep: set[Stream]) -> None:
        for entry in self.hass.config_entries.async_entries(PROTECT):
            if (api := self._api(entry.entry_id)) is None:
                continue
            for camera_id in list(api.public_bootstrap.cameras):
                await asyncio.sleep(PAUSE)
                async with self._locks[camera_id]:
                    try:
                        streams = await self._async_read(api, camera_id)
                    except Exception as err:  # noqa: BLE001 - next camera
                        _LOGGER.debug("Could not read %s: %s", camera_id, err)
                        continue
                    if streams is None:
                        continue
                    for quality in streams.get_active_stream_qualities():
                        stream = Stream(entry.entry_id, camera_id, str(quality))
                        if (
                            stream not in keep
                            and stream not in self._timers
                            and not self.is_held(stream)
                        ):
                            await self._async_delete(stream)

    @callback
    def _hide_repairs(self) -> None:
        """Ignore Protect's notes about closed streams: here that is on purpose."""
        registry = ir.async_get(self.hass)
        for (domain, issue_id), issue in list(registry.issues.items()):
            if (
                domain == PROTECT
                and issue_id.startswith("rtsp_disabled_")
                and issue.active
                and issue.dismissed_version != HA_VERSION
            ):
                ir.async_ignore_issue(self.hass, domain, issue_id, True)

    # ---- low delay video through go2rtc, which comes with Home Assistant ----

    @staticmethod
    def _player_name(stream: Stream) -> str:
        return f"{DOMAIN}_{stream.camera_id}_{stream.quality}"

    async def async_answer(self, stream: Stream, offer: str) -> str:
        """Exchange a browser's WebRTC offer for an answer."""
        if (relay := self.hass.data.get("go2rtc")) is None:
            raise HomeAssistantError("go2rtc is not running")
        source = await self.async_open(stream)
        base, name = relay.url.rstrip("/"), self._player_name(stream)
        limit = aiohttp.ClientTimeout(total=15)
        try:
            async with relay.session.put(
                f"{base}/api/streams",
                params={"name": name, "src": source},
                timeout=limit,
            ) as answer:
                answer.raise_for_status()
            async with relay.session.post(
                f"{base}/api/webrtc",
                params={"src": name},
                data=offer,
                headers={"Content-Type": "application/sdp"},
                timeout=limit,
            ) as answer:
                text = await answer.text()
                if answer.status >= 400 or "v=0" not in text:
                    raise HomeAssistantError(f"go2rtc answered {answer.status}")
                return text
        except (aiohttp.ClientError, TimeoutError) as err:
            # The address is not repeated here, because it opens the stream.
            raise HomeAssistantError(
                f"go2rtc did not answer ({type(err).__name__})"
            ) from err

    async def _async_forget_player(self, stream: Stream) -> None:
        if (relay := self.hass.data.get("go2rtc")) is None:
            return
        try:
            async with relay.session.delete(
                f"{relay.url.rstrip('/')}/api/streams",
                params={"src": self._player_name(stream)},
                timeout=aiohttp.ClientTimeout(total=5),
            ):
                pass
        except (aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.debug("Could not tell go2rtc: %s", type(err).__name__)
