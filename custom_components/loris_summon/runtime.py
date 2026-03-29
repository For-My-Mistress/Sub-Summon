"""Runtime helpers for Sub Summon."""

from __future__ import annotations

import asyncio
import base64
import dataclasses
from datetime import datetime, timedelta
import hashlib
import hmac
from io import BytesIO
import json
import logging
import mimetypes
from pathlib import Path
import secrets
from typing import Any
from urllib.parse import quote
from uuid import uuid4

from aiohttp import FormData  # type: ignore
from PIL import Image, ImageOps, UnidentifiedImageError  # type: ignore

from homeassistant.config_entries import ConfigEntry  # type: ignore
from homeassistant.const import ATTR_ENTITY_ID, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN  # type: ignore
from homeassistant.core import HomeAssistant  # type: ignore
from homeassistant.exceptions import HomeAssistantError  # type: ignore
from homeassistant.helpers.aiohttp_client import async_get_clientsession  # type: ignore
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er  # type: ignore
from homeassistant.helpers.dispatcher import async_dispatcher_send  # type: ignore
from homeassistant.helpers.storage import Store  # type: ignore
from homeassistant.helpers.template import Template  # type: ignore
from homeassistant.util import dt as dt_util  # type: ignore

from .const import (
    ATTR_ACKNOWLEDGED_AT,
    ATTR_ACKNOWLEDGED_BY,
    ATTR_ACTIVE,
    ATTR_ATTACHMENT_PATH,
    ATTR_COOLDOWN_UNTIL,
    ATTR_DISPOSITION,
    ATTR_EMERGENCY_ACKNOWLEDGED_AFTER_SECONDS,
    ATTR_EVENT_ID,
    ATTR_HISTORY,
    ATTR_LAST_TRIGGERED_AT,
    ATTR_MESSAGE,
    ATTR_NEXT_REMINDER_AT,
    ATTR_PENDING_ACK,
    ATTR_PRIORITY,
    ATTR_PUSHOVER_ACKNOWLEDGED,
    ATTR_PUSHOVER_ACKNOWLEDGED_AT,
    ATTR_PUSHOVER_ACKNOWLEDGED_BY,
    ATTR_PUSHOVER_ACKNOWLEDGED_BY_DEVICE,
    ATTR_PUSHOVER_EXPIRED,
    ATTR_PUSHOVER_EXPIRES_AT,
    ATTR_PUSHOVER_LAST_DELIVERED_AT,
    ATTR_PUSHOVER_RECEIPT,
    ATTR_RATE_LIMITED_UNTIL,
    ATTR_REMINDER_COUNT,
    ATTR_SOURCE,
    ATTR_TRIGGERED_AT,
    CONF_ALERT_TITLE,
    CONF_API_TOKEN,
    CONF_COOLDOWN_SECONDS,
    CONF_DEBUG_LOGGING,
    CONF_ENABLE_WEB,
    CONF_HISTORY_SIZE,
    CONF_LIGHT_FLASH_BRIGHTNESS,
    CONF_LIGHT_FLASH_COLOR,
    CONF_LIGHT_FLASH_COUNT,
    CONF_LIGHT_FLASH_DURATION,
    CONF_LIGHT_TARGET,
    CONF_MAX_TRIGGERS_PER_WINDOW,
    CONF_MESSAGE_TEMPLATE,
    CONF_PUSHOVER_APP_TOKEN,
    CONF_PUSHOVER_DEVICE,
    CONF_PUSHOVER_SOUND_DEFAULT,
    CONF_PUSHOVER_SOUND_EMERGENCY,
    CONF_PUSHOVER_SOUND_LOW,
    CONF_PUSHOVER_SOUND_LOWEST,
    CONF_PUSHOVER_SOUND_NORMAL,
    CONF_PUSHOVER_USER_KEY,
    CONF_RATE_LIMIT_WINDOW_SECONDS,
    CONF_TRIGGER_LIGHTS,
    CONF_WEB_PASSWORD,
    CONF_WEB_USERNAME,
    DEFAULT_ALERT_TITLE,
    DEFAULT_COOLDOWN_SECONDS,
    DEFAULT_ENABLE_WEB,
    DEFAULT_HISTORY_SIZE,
    DEFAULT_LIGHT_FLASH_BRIGHTNESS,
    DEFAULT_LIGHT_FLASH_COLOR,
    DEFAULT_LIGHT_FLASH_COUNT,
    DEFAULT_LIGHT_FLASH_DURATION,
    DEFAULT_MAX_TRIGGERS_PER_WINDOW,
    DEFAULT_MESSAGE_TEMPLATE,
    DEFAULT_PUSHOVER_APP_TOKEN,
    DEFAULT_PUSHOVER_DEVICE,
    DEFAULT_PUSHOVER_EMERGENCY_EXPIRE,
    DEFAULT_PUSHOVER_EMERGENCY_RETRY,
    DEFAULT_PUSHOVER_SOUND_DEFAULT,
    DEFAULT_PUSHOVER_SOUND_EMERGENCY,
    DEFAULT_PUSHOVER_SOUND_LOW,
    DEFAULT_PUSHOVER_SOUND_LOWEST,
    DEFAULT_PUSHOVER_SOUND_NORMAL,
    DEFAULT_PUSHOVER_USER_KEY,
    DEFAULT_RATE_LIMIT_WINDOW_SECONDS,
    DEFAULT_SUMMON_MESSAGE,
    DEFAULT_SUMMON_PRIORITY,
    DEFAULT_TRIGGER_LIGHTS,
    DEFAULT_WEB_PASSWORD,
    DEFAULT_WEB_USERNAME,
    DISPATCH_STATE_UPDATED,
    DOMAIN,
    EVENT_ACKNOWLEDGED,
    EVENT_TRIGGERED,
    PUSHOVER_CALLBACK_PATH,
    PUSHOVER_PRIORITY_DEFAULT,
    PUSHOVER_PRIORITY_EMERGENCY,
    PUSHOVER_PRIORITY_LOW,
    PUSHOVER_PRIORITY_LOWEST,
    PUSHOVER_PRIORITY_NORMAL,
)

_LOGGER = logging.getLogger(__name__)

RESTORE_BASE_ATTRS = ("brightness", "effect")
RESTORE_COLOR_ATTRS = (
    "rgbww_color",
    "rgbw_color",
    "rgb_color",
    "hs_color",
    "xy_color",
    "color_temp_kelvin",
    "color_temp",
    "white",
)
LIGHT_RESTORE_RETRIES = 5
LIGHT_RESTORE_RETRY_DELAY = 0.5
REMINDER_INTERVAL_SECONDS = 300
STORE_VERSION = 1
STORE_ACTIVE_EVENT_ID = "active_event_id"
STORE_WATCHED_EVENTS = "watched_events"
SUMMARY_ACTIVE_EVENT = "active_event"
SUMMARY_MATCHING_EVENT = "matching_event"
SUMMARY_WATCHED_EVENTS = "watched_events"
WEB_JWT_MAX_AGE_SECONDS = 604800
WEB_JWT_REFRESH_WINDOW_SECONDS = 43200
ATTACHMENT_MAX_BYTES = 5_242_880
ATTACHMENT_PROCESS_MAX_BYTES = 26_214_400
ATTACHMENT_MIN_DIMENSION = 160
IMAGE_SUFFIXES = {".gif", ".jpeg", ".jpg", ".png", ".webp"}
PUSHOVER_ATTACHMENT_SUFFIXES = {".gif", ".jpeg", ".jpg", ".png"}
JPEG_SAVE_QUALITIES = (92, 85, 75, 65)
RESIZE_SCALE_FACTOR = 0.82
PUSHOVER_MESSAGES_URL = "https://api.pushover.net/1/messages.json"
PUSHOVER_RECEIPT_CANCEL_URL = "https://api.pushover.net/1/receipts/{receipt}/cancel.json"
PRIORITY_VALUE_MAP = {
    PUSHOVER_PRIORITY_LOWEST: -2,
    PUSHOVER_PRIORITY_LOW: -1,
    PUSHOVER_PRIORITY_DEFAULT: 0,
    PUSHOVER_PRIORITY_NORMAL: 1,
    PUSHOVER_PRIORITY_EMERGENCY: 2,
}
PRIORITY_ALIASES = {
    "-2": PUSHOVER_PRIORITY_LOWEST,
    "-1": PUSHOVER_PRIORITY_LOW,
    "0": PUSHOVER_PRIORITY_DEFAULT,
    "1": PUSHOVER_PRIORITY_NORMAL,
    "2": PUSHOVER_PRIORITY_EMERGENCY,
    "default": PUSHOVER_PRIORITY_DEFAULT,
    "emergency": PUSHOVER_PRIORITY_EMERGENCY,
    "low": PUSHOVER_PRIORITY_LOW,
    "lowest": PUSHOVER_PRIORITY_LOWEST,
    "normal": PUSHOVER_PRIORITY_DEFAULT,
    "high": PUSHOVER_PRIORITY_NORMAL,
}


@dataclasses.dataclass(slots=True)
class LightSnapshot:
    # Preserve the original light state so flashing can be reversed safely
    entity_id: str
    state: str
    attributes: dict[str, Any]


def _jwt_b64encode(data: bytes) -> str:
    # Encode JWT segments without padding so the token stays URL safe
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _jwt_b64decode(segment: str) -> bytes:
    # Restore missing padding because JWT omits it by design
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(f"{segment}{padding}")


def _normalize_priority(priority: Any) -> str | None:
    # Accept both labels and numeric inputs so every surface can use one shared mapping
    value = str(priority).strip().lower()
    if not value:
        return DEFAULT_SUMMON_PRIORITY
    return PRIORITY_ALIASES.get(value)


def _looks_like_image(filename: str, mime_type: str | None) -> bool:
    # Restrict uploads to images because Pushover attachments here are meant for image notifications
    if mime_type and mime_type.startswith("image/"):
        return True
    return Path(filename).suffix.lower() in IMAGE_SUFFIXES


def _normalize_attachment_image(
    filename: str,
    data: bytes,
    mime_type: str | None,
) -> tuple[str, bytes]:
    # Convert uploads into formats that Pushover consistently renders across sources
    if not _looks_like_image(filename, mime_type):
        raise ValueError("attachment is not a supported image")
    if len(data) > ATTACHMENT_PROCESS_MAX_BYTES:
        raise ValueError("attachment exceeds the 25 MB processing limit")

    try:
        with Image.open(BytesIO(data)) as image:
            image.load()
            normalized = ImageOps.exif_transpose(image)
            if getattr(normalized, "is_animated", False):
                normalized.seek(0)
                first_frame = normalized.copy()
            else:
                first_frame = normalized.copy()
    except (OSError, UnidentifiedImageError, ValueError) as err:
        raise ValueError("attachment is not a supported image") from err

    suffix = Path(filename).suffix.lower()
    if suffix in PUSHOVER_ATTACHMENT_SUFFIXES and len(data) <= ATTACHMENT_MAX_BYTES:
        return filename, data

    return _render_attachment_under_limit(Path(filename).stem or "attachment", first_frame)


def _image_has_alpha(image: Image.Image) -> bool:
    # Preserve transparency when possible so converted screenshots still look correct
    if image.mode in {"RGBA", "LA"}:
        return True
    return bool(image.info.get("transparency"))


def _render_attachment_under_limit(stem: str, image: Image.Image) -> tuple[str, bytes]:
    # Resize and recompress until the file fits under Pushover's attachment limit
    resampling_module = getattr(Image, "Resampling", Image)
    working = image.copy()
    for _ in range(8):
        candidate = _best_attachment_candidate(stem, working)
        if candidate is not None:
            return candidate
        next_width = max(ATTACHMENT_MIN_DIMENSION, int(
            working.width * RESIZE_SCALE_FACTOR))
        next_height = max(
            ATTACHMENT_MIN_DIMENSION,
            int(working.height * RESIZE_SCALE_FACTOR),
        )
        if (next_width, next_height) == working.size:
            break
        working = working.resize(
            (next_width, next_height), resampling_module.LANCZOS)
    raise ValueError("attachment exceeds the 5 MB pushover limit")


def _best_attachment_candidate(stem: str, image: Image.Image) -> tuple[str, bytes] | None:
    # Prefer visually cleaner formats first, then fall back to JPEG when size is the blocker
    rgba_image = image.convert("RGBA")
    png_buffer = BytesIO()
    rgba_image.save(png_buffer, format="PNG", optimize=True)
    png_bytes = png_buffer.getvalue()
    if len(png_bytes) <= ATTACHMENT_MAX_BYTES:
        return f"{stem}.png", png_bytes

    flattened = _flatten_for_jpeg(rgba_image)
    for quality in JPEG_SAVE_QUALITIES:
        jpeg_buffer = BytesIO()
        flattened.save(
            jpeg_buffer,
            format="JPEG",
            quality=quality,
            optimize=True,
        )
        jpeg_bytes = jpeg_buffer.getvalue()
        if len(jpeg_bytes) <= ATTACHMENT_MAX_BYTES:
            return f"{stem}.jpg", jpeg_bytes
    return None


def _flatten_for_jpeg(image: Image.Image) -> Image.Image:
    # Remove transparency against a neutral background because JPEG cannot encode alpha
    background = Image.new("RGB", image.size, (255, 255, 255))
    alpha = image.getchannel("A") if "A" in image.getbands() else None
    background.paste(image.convert("RGB"), mask=alpha)
    return background


@dataclasses.dataclass(slots=True)
class TriggerResult:
    # Carry the trigger outcome through HTTP and browser response helpers
    accepted: bool
    disposition: str
    message: str
    source: str
    priority: str | None = None
    event_id: str | None = None
    cooldown_until: str | None = None
    rate_limited_until: str | None = None


class subSummonRuntime:
    """Own the configured notification, throttling, and state."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        # Keep runtime-only state in memory and persist only the summon history
        self.hass = hass
        self.entry = entry
        self._store = Store[dict[str, Any]](
            hass, STORE_VERSION, f"{DOMAIN}.{entry.entry_id}.state"
        )
        self._history: list[dict[str, Any]] = []
        self._active_event_id: str | None = None
        self._last_trigger_at: datetime | None = None
        self._recent_trigger_times: list[datetime] = []
        self._reminder_task: asyncio.Task[None] | None = None
        self._watched_events: dict[str, dict[str, Any]] = {}

    async def async_initialize(self) -> None:
        # Restore persisted summon state so entities survive Home Assistant restarts
        stored = await self._store.async_load()
        if not stored:
            return

        history = stored.get(ATTR_HISTORY, [])
        if isinstance(history, list):
            self._history = [
                dict(item) for item in history if isinstance(item, dict)
            ][: self._history_size()]

        watched_events = stored.get(STORE_WATCHED_EVENTS, [])
        if isinstance(watched_events, list):
            self._watched_events = {}
            for item in watched_events:
                if not isinstance(item, dict):
                    continue
                event_id = str(item.get(ATTR_EVENT_ID) or "").strip()
                if not event_id:
                    continue
                history_item = next(
                    (
                        record
                        for record in self._history
                        if str(record.get(ATTR_EVENT_ID) or "") == event_id
                    ),
                    None,
                )
                self._watched_events[event_id] = history_item if history_item is not None else dict(item)

        self._active_event_id = stored.get(STORE_ACTIVE_EVENT_ID)
        last_triggered = stored.get(ATTR_LAST_TRIGGERED_AT)
        if isinstance(last_triggered, str):
            self._last_trigger_at = dt_util.parse_datetime(last_triggered)

        self._debug(
            "restored %s history items with active event %s",
            len(self._history),
            self._active_event_id,
        )
        active = self._active_event_record()
        if active is not None:
            # Rebuild the watch snapshot for restored emergency summons if an older store missed it
            if (
                self._is_emergency_event(active)
                and str(active.get(ATTR_PUSHOVER_RECEIPT) or "").strip()
                and not str(active.get(ATTR_ACKNOWLEDGED_AT) or "").strip()
                and not str(active.get(ATTR_PUSHOVER_ACKNOWLEDGED_AT) or "").strip()
            ):
                self._watched_events.setdefault(str(active[ATTR_EVENT_ID]), active)
            self._restore_reminder_state()
            self._ensure_reminder_task()
        self._notify_state_changed()

    async def async_trigger(
        self,
        message: str,
        source: str = "external",
        priority: Any = None,
        attachment_path: str | None = None,
    ) -> TriggerResult:
        now = dt_util.utcnow()
        # Reuse the same admission checks everywhere so the web UI and API agree on throttling
        preview = self._preview_trigger(message, source, now, priority)
        if not preview.accepted:
            return preview
        cleaned_message = preview.message
        cleaned_source = preview.source
        cleaned_priority = preview.priority or DEFAULT_SUMMON_PRIORITY

        entry = self._create_history_entry(
            cleaned_message,
            cleaned_source,
            cleaned_priority,
            attachment_path,
            now,
        )
        payload = dict(entry)
        payload[ATTR_PENDING_ACK] = True
        delivery_metadata = await self._send_notification(payload)
        entry.update(delivery_metadata)
        payload.update(delivery_metadata)

        # Stop the previous reminder loop before swapping in the new active summon
        self._cancel_reminder_task()
        self._supersede_previous_active(entry[ATTR_EVENT_ID])
        self._history.insert(0, entry)
        self._trim_history_entries()
        self._active_event_id = entry[ATTR_EVENT_ID]
        self._last_trigger_at = now
        self._recent_trigger_times.append(now)
        self._trim_recent_triggers(now)
        if cleaned_priority == PUSHOVER_PRIORITY_EMERGENCY and entry.get(ATTR_PUSHOVER_RECEIPT):
            self._watched_events[entry[ATTR_EVENT_ID]] = entry
        if self._lights_enabled():
            self.hass.async_create_task(self._async_flash_lights_safely())

        self.hass.bus.async_fire(EVENT_TRIGGERED, payload)
        await self._async_commit_state()
        self._ensure_reminder_task()
        self._debug("accepted summon %s from %s",
                    entry[ATTR_EVENT_ID], cleaned_source)
        return TriggerResult(
            accepted=True,
            disposition="triggered",
            message=cleaned_message,
            source=cleaned_source,
            priority=cleaned_priority,
            event_id=entry[ATTR_EVENT_ID],
        )

    def preview_trigger(
        self,
        message: str,
        source: str = "external",
        priority: Any = None,
    ) -> TriggerResult:
        # Let fast request paths check whether a summon would be accepted without waiting on slow actions
        return self._preview_trigger(message, source, dt_util.utcnow(), priority)

    async def async_test_actions(
        self,
        message: str = "Test summon",
        priority: Any = None,
        attachment_path: str | None = None,
    ) -> TriggerResult:
        # Exercise notification and light actions without mutating summon history
        normalized_priority = _normalize_priority(
            priority) or DEFAULT_SUMMON_PRIORITY
        payload = {
            ATTR_EVENT_ID: "test",
            ATTR_MESSAGE: message.strip(),
            ATTR_PRIORITY: normalized_priority,
            ATTR_SOURCE: "test",
            ATTR_TRIGGERED_AT: dt_util.utcnow().isoformat(),
            ATTR_PENDING_ACK: False,
        }
        if attachment_path:
            payload[ATTR_ATTACHMENT_PATH] = attachment_path
        await self._send_notification(payload)
        if self._lights_enabled():
            await self._flash_lights()
        self._debug("ran test actions")
        return TriggerResult(
            True,
            "test",
            payload[ATTR_MESSAGE],
            "test",
            priority=normalized_priority,
            event_id="test",
        )

    async def async_acknowledge(
        self,
        acknowledged_by: str = "service",
        source: str = "service",
        *,
        cancel_receipt: bool = True,
    ) -> dict[str, Any]:
        # Update the live record so persisted history and entities stay consistent
        active = self._active_event_record()
        if active is None:
            return {"acknowledged": False, "reason": "no_active_summon"}

        if cancel_receipt:
            await self._async_cancel_active_receipt(active)

        now = dt_util.utcnow().isoformat()
        self._apply_local_acknowledgment(active, acknowledged_by, now)
        self._active_event_id = None
        self._cancel_reminder_task()
        self._watched_events.pop(str(active.get(ATTR_EVENT_ID) or ""), None)
        payload = dict(active)
        payload[ATTR_SOURCE] = source
        self.hass.bus.async_fire(EVENT_ACKNOWLEDGED, payload)
        await self._async_commit_state()
        self._debug("acknowledged summon %s from %s",
                    active[ATTR_EVENT_ID], source)
        return {
            "acknowledged": True,
            "event_id": active[ATTR_EVENT_ID],
            "acknowledged_at": now,
        }

    async def async_acknowledge_all(
        self,
        acknowledged_by: str = "service",
        source: str = "service",
        *,
        cancel_receipts: bool = True,
    ) -> dict[str, Any]:
        # Acknowledge the active summon and any still-watched emergencies in one pass
        outstanding_events = self._outstanding_events()
        if not outstanding_events:
            return {"acknowledged": False, "reason": "no_outstanding_summons", "count": 0}

        now = dt_util.utcnow().isoformat()
        event_ids: list[str] = []
        for event in outstanding_events:
            if cancel_receipts:
                await self._async_cancel_active_receipt(event)
            self._apply_local_acknowledgment(event, acknowledged_by, now)
            payload = dict(event)
            payload[ATTR_SOURCE] = source
            self.hass.bus.async_fire(EVENT_ACKNOWLEDGED, payload)
            event_ids.append(str(event.get(ATTR_EVENT_ID) or ""))

        self._active_event_id = None
        self._cancel_reminder_task()
        self._watched_events.clear()
        await self._async_commit_state()
        self._debug(
            "acknowledged %s outstanding summons from %s",
            len(event_ids),
            source,
        )
        return {
            "acknowledged": True,
            "count": len(event_ids),
            "event_ids": event_ids,
            "acknowledged_at": now,
        }

    async def async_handle_pushover_callback(self, data: dict[str, Any]) -> dict[str, Any]:
        # Apply Pushover emergency callback data to the watched summon that created the receipt
        receipt = str(data.get("receipt", "")).strip()
        if not receipt:
            return {"ok": False, "reason": "missing_receipt"}

        event = self._watched_event_by_receipt(receipt)
        was_watched = event is not None
        if event is None:
            # Accept callbacks for known cleared events so Pushover does not keep retrying them
            event = self._event_by_receipt(receipt)
            if event is None:
                return {"ok": False, "reason": "unknown_receipt"}

        self._apply_pushover_callback_data(event, data)
        if str(data.get("acknowledged", "0")).strip() != "1":
            await self._async_commit_state()
            return {"ok": True, "receipt": receipt, "acknowledged": False}

        acknowledged_by = str(
            data.get("acknowledged_by_device")
            or data.get("acknowledged_by")
            or "pushover"
        ).strip() or "pushover"
        now = dt_util.utcnow().isoformat()
        event[ATTR_ACKNOWLEDGED_AT] = now
        event[ATTR_ACKNOWLEDGED_BY] = acknowledged_by
        event[ATTR_ACTIVE] = False
        event[ATTR_NEXT_REMINDER_AT] = None
        self._set_acknowledgment_duration(
            event,
            str(event.get(ATTR_PUSHOVER_ACKNOWLEDGED_AT) or "").strip() or now,
        )
        if event.get(ATTR_DISPOSITION) != "cancelled":
            event[ATTR_DISPOSITION] = "acknowledged"
        if str(event.get(ATTR_EVENT_ID) or "") == str(self._active_event_id or ""):
            self._active_event_id = None
            self._cancel_reminder_task()
        self._watched_events.pop(str(event.get(ATTR_EVENT_ID) or ""), None)
        if was_watched:
            payload = dict(event)
            payload[ATTR_SOURCE] = "pushover_callback"
            self.hass.bus.async_fire(EVENT_ACKNOWLEDGED, payload)
        await self._async_commit_state()
        return {
            "ok": True,
            "receipt": receipt,
            "acknowledged": True,
        }

    @property
    def active_event(self) -> dict[str, Any] | None:
        # Return a copy so callers cannot mutate the stored summon history accidentally
        active = self._active_event_record()
        return dict(active) if active else None

    @property
    def state_summary(self) -> dict[str, Any]:
        # Return detached copies because entities should observe state rather than own it
        active = self.active_event
        return {
            ATTR_LAST_TRIGGERED_AT: (
                self._last_trigger_at.isoformat() if self._last_trigger_at else None
            ),
            ATTR_PENDING_ACK: active is not None,
            ATTR_COOLDOWN_UNTIL: self._cooldown_until_iso(),
            ATTR_RATE_LIMITED_UNTIL: self._rate_limited_until_iso(),
            ATTR_HISTORY: [dict(item) for item in self._history],
            SUMMARY_ACTIVE_EVENT: active,
            SUMMARY_WATCHED_EVENTS: [dict(item) for item in self._watched_events.values()],
        }

    def browser_status(self, event_id: str | None = None) -> dict[str, Any]:
        # Include watched and recent records so the browser can reconcile SSE removals without polling
        matching = (
            self._watched_event(event_id) or self._event_record(event_id)
        ) if event_id else None
        return {
            ATTR_PENDING_ACK: self.active_event is not None,
            ATTR_HISTORY: [dict(item) for item in self._history],
            SUMMARY_ACTIVE_EVENT: self.active_event,
            SUMMARY_MATCHING_EVENT: dict(matching) if matching else None,
            SUMMARY_WATCHED_EVENTS: [dict(item) for item in self._watched_events.values()],
        }

    async def async_clear_watched_events(self) -> int:
        # Cancel watched emergency retries and close them locally so the UI stops waiting on them
        watched_items = list(self._watched_events.values())
        for item in watched_items:
            await self._async_cancel_active_receipt(item)
            item[ATTR_ACTIVE] = False
            item[ATTR_NEXT_REMINDER_AT] = None
            if item.get(ATTR_DISPOSITION) == "triggered":
                item[ATTR_DISPOSITION] = "cancelled"
            if str(item.get(ATTR_EVENT_ID) or "") == str(self._active_event_id or ""):
                self._active_event_id = None
                self._cancel_reminder_task()
        if not watched_items:
            return 0
        self._watched_events.clear()
        await self._async_commit_state()
        return len(watched_items)

    def api_token_matches(self, token: str | None) -> bool:
        # Compare against the stored API token for generic external callers
        expected = str(self._value(CONF_API_TOKEN) or "")
        return bool(token) and token == expected

    def web_page_enabled(self) -> bool:
        # Infer the enabled state for older entries so existing page setups keep working
        configured_value = self._value(CONF_ENABLE_WEB)
        if configured_value is None:
            return bool(self._web_page_username() and self._web_page_password())
        return bool(configured_value)

    def has_web_page_auth(self) -> bool:
        return self.web_page_enabled() and bool(
            self._web_page_username() and self._web_page_password()
        )

    def web_page_auth_matches(self, username: str, password: str) -> bool:
        # Compare the configured login credentials using constant time checks because this endpoint is browser facing
        expected_username = self._web_page_username()
        expected_password = self._web_page_password()
        return (
            bool(expected_username and expected_password)
            and secrets.compare_digest(username, expected_username)
            and secrets.compare_digest(password, expected_password)
        )

    def web_page_access_token(self) -> tuple[str, int]:
        # Issue a signed JWT style token so the web UI can persist auth in local storage
        issued_at = int(dt_util.utcnow().timestamp())
        expires_at = issued_at + WEB_JWT_MAX_AGE_SECONDS
        header = {"alg": "HS256", "typ": "JWT"}
        payload = {
            "exp": expires_at,
            "iat": issued_at,
            "iss": DOMAIN,
            "sub": self._web_page_username(),
            "type": "web_access",
        }
        encoded_header = _jwt_b64encode(
            json.dumps(header, separators=(",", ":")).encode("utf-8")
        )
        encoded_payload = _jwt_b64encode(
            json.dumps(payload, separators=(",", ":")).encode("utf-8")
        )
        signing_input = f"{encoded_header}.{encoded_payload}"
        signature = hmac.new(
            self._web_page_jwt_secret(),
            signing_input.encode("utf-8"),
            hashlib.sha256,
        ).digest()
        return f"{signing_input}.{_jwt_b64encode(signature)}", expires_at

    def web_page_token_claims(self, token: str | None) -> dict[str, Any] | None:
        # Verify the token signature and claims before trusting browser auth state
        if not token:
            return None
        try:
            encoded_header, encoded_payload, encoded_signature = token.split(".", 2)
            signing_input = f"{encoded_header}.{encoded_payload}"
            signature = _jwt_b64decode(encoded_signature)
            claims = json.loads(_jwt_b64decode(encoded_payload).decode("utf-8"))
        except (TypeError, ValueError, json.JSONDecodeError, UnicodeDecodeError):
            return None
        expected = hmac.new(
            self._web_page_jwt_secret(),
            signing_input.encode("utf-8"),
            hashlib.sha256,
        ).digest()
        if not secrets.compare_digest(signature, expected):
            return None
        if claims.get("iss") != DOMAIN or claims.get("type") != "web_access":
            return None
        if claims.get("sub") != self._web_page_username():
            return None
        expires_at = int(claims.get("exp") or 0)
        if expires_at <= int(dt_util.utcnow().timestamp()):
            return None
        return claims

    def web_page_token_matches(self, token: str | None) -> bool:
        # Keep auth checks simple at the call sites by exposing a boolean wrapper
        return self.web_page_token_claims(token) is not None

    def web_page_token_refresh_window_seconds(self) -> int:
        # Let the frontend renew early without hard coding token timing
        return WEB_JWT_REFRESH_WINDOW_SECONDS

    async def async_shutdown(self) -> None:
        # Cancel background reminders so unloads do not leave orphaned tasks behind
        task = self._reminder_task
        self._reminder_task = None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    async def async_store_attachment(
        self,
        filename: str,
        data: bytes,
        mime_type: str | None = None,
    ) -> str:
        # Persist uploaded images locally so reminders and resends can reuse the same attachment
        if len(data) > ATTACHMENT_PROCESS_MAX_BYTES:
            raise ValueError("attachment exceeds the 25 MB processing limit")
        normalized_filename, normalized_data = await self.hass.async_add_executor_job(
            _normalize_attachment_image,
            filename,
            data,
            mime_type,
        )
        # Keep attachments under the config directory because this integration reads them directly
        uploads_dir = self._attachment_uploads_dir()
        await self.hass.async_add_executor_job(
            lambda: uploads_dir.mkdir(parents=True, exist_ok=True)
        )
        suffix = (
            Path(normalized_filename).suffix.lower()
            or mimetypes.guess_extension(mime_type or "")
            or ".png"
        )
        target = uploads_dir / f"{uuid4().hex}{suffix}"
        await self.hass.async_add_executor_job(target.write_bytes, normalized_data)
        return str(target)

    async def _send_notification(self, payload: dict[str, Any]) -> dict[str, Any]:
        # Send notifications directly to Pushover so emergency receipts and callbacks can be tracked
        form = await self._pushover_form_data(payload)
        session = async_get_clientsession(self.hass)
        try:
            async with session.post(PUSHOVER_MESSAGES_URL, data=form) as response:
                raw = await response.text()
        except Exception as err:
            raise HomeAssistantError(f"Failed to contact Pushover: {err}") from err

        try:
            response_data = json.loads(raw)
        except Exception as err:
            raise HomeAssistantError(
                f"Pushover returned an invalid response: {raw[:200]}"
            ) from err

        if int(response_data.get("status", 0)) != 1:
            errors = response_data.get("errors") or [raw[:200] or "unknown error"]
            raise HomeAssistantError(
                f"Pushover send failed: {', '.join(str(item) for item in errors)}"
            )

        return self._pushover_delivery_metadata(payload, response_data)

    async def _async_save_state(self) -> None:
        # Persist only the pieces that need to survive a restart
        await self._store.async_save(
            {
                ATTR_HISTORY: self._history[: self._history_size()],
                STORE_ACTIVE_EVENT_ID: self._active_event_id,
                STORE_WATCHED_EVENTS: [dict(item) for item in self._watched_events.values()],
                ATTR_LAST_TRIGGERED_AT: (
                    self._last_trigger_at.isoformat() if self._last_trigger_at else None
                ),
            }
        )

    def _value(self, key: str) -> Any:
        return self.entry.options.get(key, self.entry.data.get(key))

    def _bool_value(self, key: str, default: bool) -> bool:
        # Respect explicit false values while still handling missing options from older entries
        value = self._value(key)
        return default if value is None else bool(value)

    def _lights_enabled(self) -> bool:
        return self._bool_value(CONF_TRIGGER_LIGHTS, DEFAULT_TRIGGER_LIGHTS)

    def _debug(self, message: str, *args: Any) -> None:
        # Emit optional runtime logs without polluting normal Home Assistant logs
        if self._bool_value(CONF_DEBUG_LOGGING, False):
            _LOGGER.info(
                "Sub Summon debug [%s] " + message, self.entry.title, *args)

    def _active_event_record(self) -> dict[str, Any] | None:
        if not self._active_event_id:
            return None
        return next(
            (
                item
                for item in self._history
                if item.get(ATTR_EVENT_ID) == self._active_event_id
            ),
            None,
        )

    def _render_message(self, payload: dict[str, Any]) -> str:
        # Fall back to the raw summon message so delivery still works if the template breaks
        template_text = self._value(
            CONF_MESSAGE_TEMPLATE) or DEFAULT_MESSAGE_TEMPLATE
        try:
            return Template(template_text, self.hass).async_render(
                payload, parse_result=False
            )
        except HomeAssistantError as err:
            _LOGGER.warning("Failed to render Sub Summon template: %s", err)
            return str(payload[ATTR_MESSAGE])

    async def _pushover_form_data(self, payload: dict[str, Any]) -> FormData:
        # Build one multipart request so Pushover can receive both text fields and image attachments
        priority_label = _normalize_priority(payload.get(ATTR_PRIORITY)) or DEFAULT_SUMMON_PRIORITY
        form = FormData()
        form.add_field("token", self._pushover_app_token())
        form.add_field("user", self._pushover_user_key())
        device = self._pushover_device()
        if device:
            form.add_field("device", device)
        form.add_field("title", str(self._value(CONF_ALERT_TITLE) or DEFAULT_ALERT_TITLE))
        form.add_field("message", self._render_message(payload))
        form.add_field("priority", str(PRIORITY_VALUE_MAP[priority_label]))
        pushover_sound = self._pushover_sound_for_priority(priority_label)
        if pushover_sound:
            form.add_field("sound", pushover_sound)
        if priority_label == PUSHOVER_PRIORITY_EMERGENCY:
            form.add_field("retry", str(DEFAULT_PUSHOVER_EMERGENCY_RETRY))
            form.add_field("expire", str(DEFAULT_PUSHOVER_EMERGENCY_EXPIRE))
            callback_url = self._pushover_callback_url()
            if callback_url:
                form.add_field("callback", callback_url)
            else:
                _LOGGER.warning(
                    "Sub Summon could not determine a public Home Assistant URL for the Pushover callback"
                )
        attachment_path = str(payload.get(ATTR_ATTACHMENT_PATH) or "").strip()
        if attachment_path and Path(attachment_path).exists():
            attachment_bytes = await self.hass.async_add_executor_job(
                Path(attachment_path).read_bytes
            )
            form.add_field(
                "attachment",
                attachment_bytes,
                filename=Path(attachment_path).name,
                content_type=mimetypes.guess_type(attachment_path)[0] or "application/octet-stream",
            )
        return form

    def _pushover_delivery_metadata(
        self,
        payload: dict[str, Any],
        response_data: dict[str, Any],
    ) -> dict[str, Any]:
        # Persist receipt details for emergency messages so callbacks and UI polling can find them later
        priority_label = _normalize_priority(payload.get(ATTR_PRIORITY)) or DEFAULT_SUMMON_PRIORITY
        if priority_label != PUSHOVER_PRIORITY_EMERGENCY:
            return {}
        receipt = str(response_data.get("receipt", "")).strip()
        metadata: dict[str, Any] = {
            ATTR_PUSHOVER_ACKNOWLEDGED: False,
            ATTR_PUSHOVER_ACKNOWLEDGED_AT: None,
            ATTR_PUSHOVER_ACKNOWLEDGED_BY: None,
            ATTR_PUSHOVER_ACKNOWLEDGED_BY_DEVICE: None,
            ATTR_PUSHOVER_EXPIRED: False,
            ATTR_PUSHOVER_EXPIRES_AT: _unix_timestamp_to_iso(
                dt_util.parse_datetime(str(payload.get(ATTR_TRIGGERED_AT) or "")).timestamp()
                + DEFAULT_PUSHOVER_EMERGENCY_EXPIRE
                if dt_util.parse_datetime(str(payload.get(ATTR_TRIGGERED_AT) or "")) is not None
                else None
            ),
            ATTR_PUSHOVER_LAST_DELIVERED_AT: payload.get(ATTR_TRIGGERED_AT),
            ATTR_PUSHOVER_RECEIPT: receipt or None,
        }
        if receipt:
            self._debug("received Pushover emergency receipt %s", receipt)
        else:
            _LOGGER.warning("Emergency Pushover send did not return a receipt")
        return metadata

    def _pushover_sound_for_priority(self, priority: str) -> str:
        # Resolve sounds from the priority specific config so the caller can shape alert tone per urgency
        sound_map = {
            PUSHOVER_PRIORITY_LOWEST: str(
                self._value(
                    CONF_PUSHOVER_SOUND_LOWEST) or DEFAULT_PUSHOVER_SOUND_LOWEST
            ).strip(),
            PUSHOVER_PRIORITY_LOW: str(
                self._value(
                    CONF_PUSHOVER_SOUND_LOW) or DEFAULT_PUSHOVER_SOUND_LOW
            ).strip(),
            PUSHOVER_PRIORITY_DEFAULT: str(
                self._value(
                    CONF_PUSHOVER_SOUND_DEFAULT) or DEFAULT_PUSHOVER_SOUND_DEFAULT
            ).strip(),
            PUSHOVER_PRIORITY_NORMAL: str(
                self._value(
                    CONF_PUSHOVER_SOUND_NORMAL) or DEFAULT_PUSHOVER_SOUND_NORMAL
            ).strip(),
            PUSHOVER_PRIORITY_EMERGENCY: str(
                self._value(
                    CONF_PUSHOVER_SOUND_EMERGENCY) or DEFAULT_PUSHOVER_SOUND_EMERGENCY
            ).strip(),
        }
        return sound_map.get(priority, "")

    def _attachment_uploads_dir(self) -> Path:
        # Keep upload files inside the Home Assistant config directory for reminders and retries
        return Path(self.hass.config.path("sub_summon_uploads"))

    def _pushover_app_token(self) -> str:
        return str(self._value(CONF_PUSHOVER_APP_TOKEN) or DEFAULT_PUSHOVER_APP_TOKEN).strip()

    def _pushover_user_key(self) -> str:
        return str(self._value(CONF_PUSHOVER_USER_KEY) or DEFAULT_PUSHOVER_USER_KEY).strip()

    def _pushover_device(self) -> str:
        return str(self._value(CONF_PUSHOVER_DEVICE) or DEFAULT_PUSHOVER_DEVICE).strip()

    def _pushover_callback_url(self) -> str | None:
        # Prefer the configured external URL so Pushover can reach the callback endpoint from the Internet
        base_url = self._public_base_url()
        api_token = str(self._value(CONF_API_TOKEN) or "").strip()
        if not base_url or not api_token:
            return None
        return f"{base_url}{PUSHOVER_CALLBACK_PATH}?token={quote(api_token, safe='')}"

    def _public_base_url(self) -> str | None:
        # Read the public base URL defensively because Home Assistant stores it in different places across versions
        candidates = (
            getattr(self.hass.config, "external_url", None),
            getattr(getattr(self.hass.config, "api", None), "base_url", None),
        )
        for candidate in candidates:
            if isinstance(candidate, str) and candidate.strip():
                return candidate.rstrip("/")
        return None

    def _web_page_username(self) -> str:
        return str(self._value(CONF_WEB_USERNAME) or DEFAULT_WEB_USERNAME).strip()

    def _web_page_password(self) -> str:
        return str(self._value(CONF_WEB_PASSWORD) or DEFAULT_WEB_PASSWORD).strip()

    def _web_page_jwt_secret(self) -> bytes:
        # Bind web auth tokens to this config entry and the current web credentials
        return "|".join(
            (
                self.entry.entry_id,
                str(self._value(CONF_API_TOKEN) or ""),
                self._web_page_username(),
                self._web_page_password(),
            )
        ).encode("utf-8")

    async def _async_send_reminder(self, active: dict[str, Any]) -> None:
        # Reuse the summon payload so reminder notifications follow the same template and target
        now = dt_util.utcnow()
        next_reminder_at = self._next_reminder_at(now).isoformat()
        next_count = int(active.get(ATTR_REMINDER_COUNT, 0)) + 1
        payload = dict(active)
        payload[ATTR_REMINDER_COUNT] = next_count
        payload[ATTR_PENDING_ACK] = True
        payload["reminder"] = True
        try:
            await self._send_notification(payload)
        except Exception as err:
            # Move the schedule forward even on delivery failures so retries stay bounded
            active[ATTR_NEXT_REMINDER_AT] = next_reminder_at
            await self._async_commit_state()
            _LOGGER.warning("Failed to send Sub Summon reminder: %s", err)
            return
        active[ATTR_REMINDER_COUNT] = next_count
        active[ATTR_NEXT_REMINDER_AT] = next_reminder_at
        await self._async_commit_state()
        self._debug(
            "sent reminder %s for summon %s",
            active[ATTR_REMINDER_COUNT],
            active[ATTR_EVENT_ID],
        )

    async def _async_flash_lights_safely(self) -> None:
        # Keep light failures out of the HTTP response path because summon delivery is the primary action
        try:
            await self._flash_lights()
        except Exception as err:
            _LOGGER.warning("Failed to flash Sub Summon lights: %s", err)

    async def _async_commit_state(self) -> None:
        # Save then fan out dispatcher updates so entities always read persisted state
        await self._async_save_state()
        self._notify_state_changed()

    def _notify_state_changed(self) -> None:
        async_dispatcher_send(self.hass, DISPATCH_STATE_UPDATED)

    def _history_size(self) -> int:
        return int(self._value(CONF_HISTORY_SIZE) or DEFAULT_HISTORY_SIZE)

    def _preview_trigger(
        self,
        message: str,
        source: str,
        now: datetime,
        priority: Any = None,
    ) -> TriggerResult:
        # Normalize inputs once so every caller gets the same acceptance result
        cleaned_message = message.strip() or DEFAULT_SUMMON_MESSAGE
        cleaned_source = source.strip() or "external"
        cleaned_priority = _normalize_priority(priority)
        if cleaned_priority is None:
            return TriggerResult(
                accepted=False,
                disposition="invalid_priority",
                message=cleaned_message,
                source=cleaned_source,
            )

        cooldown_until = self._cooldown_until()
        if cooldown_until and now < cooldown_until:
            self._debug(
                "rejected summon from %s because cooldown is active", cleaned_source)
            return TriggerResult(
                accepted=False,
                disposition="cooldown",
                message=cleaned_message,
                source=cleaned_source,
                priority=cleaned_priority,
                cooldown_until=cooldown_until.isoformat(),
            )

        rate_limited_until = self._rate_limited_until(now)
        if rate_limited_until is not None:
            self._debug(
                "rejected summon from %s because rate limit is active", cleaned_source)
            return TriggerResult(
                accepted=False,
                disposition="rate_limited",
                message=cleaned_message,
                source=cleaned_source,
                priority=cleaned_priority,
                rate_limited_until=rate_limited_until.isoformat(),
            )

        return TriggerResult(
            accepted=True,
            disposition="triggered",
            message=cleaned_message,
            source=cleaned_source,
            priority=cleaned_priority,
        )

    def _restore_reminder_state(self) -> None:
        # Backfill reminder metadata for summons created before reminders were added
        active = self._active_event_record()
        if active is None:
            return
        if self._is_emergency_event(active):
            active[ATTR_NEXT_REMINDER_AT] = None
            return
        active.setdefault(ATTR_REMINDER_COUNT, 0)
        active.setdefault(
            ATTR_NEXT_REMINDER_AT,
            self._next_reminder_at(self._event_time(active)).isoformat(),
        )

    def _ensure_reminder_task(self) -> None:
        # Run at most one reminder loop because only one summon can be active
        active = self._active_event_record()
        if active is None or self._is_emergency_event(active):
            return
        if self._reminder_task is not None and not self._reminder_task.done():
            return
        self._reminder_task = self.hass.async_create_task(
            self._async_reminder_loop())

    def _cancel_reminder_task(self) -> None:
        # Cancel the current reminder loop before switching the active summon
        if self._reminder_task is None:
            return
        self._reminder_task.cancel()
        self._reminder_task = None

    async def _async_reminder_loop(self) -> None:
        # Keep reminding until the summon is acknowledged or superseded
        try:
            while True:
                active = self._active_event_record()
                if active is None:
                    return
                await asyncio.sleep(self._seconds_until_reminder(active))
                active = self._active_event_record()
                if active is None:
                    return
                await self._async_send_reminder(active)
        except asyncio.CancelledError:
            raise

    def _seconds_until_reminder(self, active: dict[str, Any]) -> float:
        # Honor the stored next reminder time so reminders resume cleanly after restarts
        next_reminder = dt_util.parse_datetime(
            str(active.get(ATTR_NEXT_REMINDER_AT) or ""))
        if next_reminder is None:
            next_reminder = self._next_reminder_at(dt_util.utcnow())
            active[ATTR_NEXT_REMINDER_AT] = next_reminder.isoformat()
        return max(0.0, (next_reminder - dt_util.utcnow()).total_seconds())

    def _next_reminder_at(self, base_time: datetime) -> datetime:
        return base_time + timedelta(seconds=REMINDER_INTERVAL_SECONDS)

    def _event_time(self, event: dict[str, Any]) -> datetime:
        # Fall back to now so malformed restored state does not break the reminder loop
        triggered_at = dt_util.parse_datetime(
            str(event.get(ATTR_TRIGGERED_AT) or ""))
        return triggered_at or dt_util.utcnow()

    def _is_emergency_event(self, event: dict[str, Any]) -> bool:
        # Let Pushover own the retry loop for emergency summons
        return (
            _normalize_priority(event.get(ATTR_PRIORITY)) or DEFAULT_SUMMON_PRIORITY
        ) == PUSHOVER_PRIORITY_EMERGENCY

    def _cooldown_until(self) -> datetime | None:
        # Base cooldown on the last accepted summon so retries do not spam the target
        if self._last_trigger_at is None:
            return None
        seconds = int(self._value(CONF_COOLDOWN_SECONDS)
                      or DEFAULT_COOLDOWN_SECONDS)
        if seconds <= 0:
            return None
        return self._last_trigger_at + timedelta(seconds=seconds)

    def _cooldown_until_iso(self) -> str | None:
        cooldown_until = self._cooldown_until()
        if cooldown_until is None or dt_util.utcnow() >= cooldown_until:
            return None
        return cooldown_until.isoformat()

    def _trim_recent_triggers(self, now: datetime) -> None:
        # Drop old trigger timestamps before evaluating the sliding rate limit window
        window = int(self._value(CONF_RATE_LIMIT_WINDOW_SECONDS)
                     or DEFAULT_RATE_LIMIT_WINDOW_SECONDS)
        threshold = now - timedelta(seconds=window)
        self._recent_trigger_times = [
            stamp for stamp in self._recent_trigger_times if stamp > threshold]

    def _rate_limited_until(self, now: datetime) -> datetime | None:
        self._trim_recent_triggers(now)
        limit = int(self._value(CONF_MAX_TRIGGERS_PER_WINDOW)
                    or DEFAULT_MAX_TRIGGERS_PER_WINDOW)
        if len(self._recent_trigger_times) < limit:
            return None
        window = int(self._value(CONF_RATE_LIMIT_WINDOW_SECONDS)
                     or DEFAULT_RATE_LIMIT_WINDOW_SECONDS)
        return self._recent_trigger_times[0] + timedelta(seconds=window)

    def _rate_limited_until_iso(self) -> str | None:
        blocked_until = self._rate_limited_until(dt_util.utcnow())
        if blocked_until is None or dt_util.utcnow() >= blocked_until:
            return None
        return blocked_until.isoformat()

    def _create_history_entry(
        self,
        message: str,
        source: str,
        priority: str,
        attachment_path: str | None,
        now: datetime,
    ) -> dict[str, Any]:
        # Record full summon details so history and audit state stay useful after restarts
        entry = {
            ATTR_EVENT_ID: uuid4().hex,
            ATTR_MESSAGE: message,
            ATTR_NEXT_REMINDER_AT: None if priority == PUSHOVER_PRIORITY_EMERGENCY else self._next_reminder_at(now).isoformat(),
            ATTR_REMINDER_COUNT: 0,
            ATTR_PRIORITY: priority,
            ATTR_SOURCE: source,
            ATTR_TRIGGERED_AT: now.isoformat(),
            ATTR_ACKNOWLEDGED_AT: None,
            ATTR_ACKNOWLEDGED_BY: None,
            ATTR_DISPOSITION: "triggered",
            ATTR_EMERGENCY_ACKNOWLEDGED_AFTER_SECONDS: None,
            ATTR_ACTIVE: True,
            ATTR_PUSHOVER_ACKNOWLEDGED: False,
            ATTR_PUSHOVER_ACKNOWLEDGED_AT: None,
            ATTR_PUSHOVER_ACKNOWLEDGED_BY: None,
            ATTR_PUSHOVER_ACKNOWLEDGED_BY_DEVICE: None,
            ATTR_PUSHOVER_EXPIRED: False,
            ATTR_PUSHOVER_EXPIRES_AT: None,
            ATTR_PUSHOVER_LAST_DELIVERED_AT: None,
            ATTR_PUSHOVER_RECEIPT: None,
        }
        if attachment_path:
            entry[ATTR_ATTACHMENT_PATH] = attachment_path
        return entry

    def _event_record(self, event_id: str | None) -> dict[str, Any] | None:
        # Look up a stored summon by event id so the browser can poll one specific event
        if not event_id:
            return None
        return next(
            (
                item
                for item in self._history
                if item.get(ATTR_EVENT_ID) == event_id
            ),
            None,
        )

    def _watched_event(self, event_id: str | None) -> dict[str, Any] | None:
        # Prefer the live watched snapshot so browser status can survive history trimming
        watched_id = str(event_id or "").strip()
        if not watched_id:
            return None
        return self._watched_events.get(watched_id)

    def _event_by_receipt(self, receipt: str) -> dict[str, Any] | None:
        # Map Pushover callback receipts back to the summon that created them
        return next(
            (
                item
                for item in self._history
                if str(item.get(ATTR_PUSHOVER_RECEIPT) or "") == receipt
            ),
            None,
        )

    def _watched_event_by_receipt(self, receipt: str) -> dict[str, Any] | None:
        # Resolve callbacks from the active watch snapshot before falling back to archived history
        watched_receipt = str(receipt or "").strip()
        if not watched_receipt:
            return None
        return next(
            (
                item
                for item in self._watched_events.values()
                if str(item.get(ATTR_PUSHOVER_RECEIPT) or "") == watched_receipt
            ),
            None,
        )

    def _apply_pushover_callback_data(self, event: dict[str, Any], data: dict[str, Any]) -> None:
        # Copy callback fields onto the stored summon record before any local acknowledgment happens
        event[ATTR_PUSHOVER_ACKNOWLEDGED] = str(data.get("acknowledged", "0")).strip() == "1"
        event[ATTR_PUSHOVER_ACKNOWLEDGED_AT] = _unix_timestamp_to_iso(data.get("acknowledged_at"))
        event[ATTR_PUSHOVER_ACKNOWLEDGED_BY] = str(data.get("acknowledged_by") or "").strip() or None
        event[ATTR_PUSHOVER_ACKNOWLEDGED_BY_DEVICE] = str(
            data.get("acknowledged_by_device") or ""
        ).strip() or None

    def _apply_local_acknowledgment(
        self,
        event: dict[str, Any],
        acknowledged_by: str,
        acknowledged_at_iso: str,
    ) -> None:
        # Keep manual acknowledgments aligned across the active event and watched emergencies
        event[ATTR_ACKNOWLEDGED_AT] = acknowledged_at_iso
        event[ATTR_ACKNOWLEDGED_BY] = acknowledged_by
        event[ATTR_DISPOSITION] = "acknowledged"
        event[ATTR_ACTIVE] = False
        event[ATTR_NEXT_REMINDER_AT] = None
        self._set_acknowledgment_duration(event, acknowledged_at_iso)

    def _set_acknowledgment_duration(
        self,
        event: dict[str, Any],
        acknowledged_at_iso: str | None,
    ) -> None:
        # Persist emergency acknowledgment latency so browser toasts and history stay consistent
        if not self._is_emergency_event(event):
            event[ATTR_EMERGENCY_ACKNOWLEDGED_AFTER_SECONDS] = None
            return
        triggered_at = dt_util.parse_datetime(str(event.get(ATTR_TRIGGERED_AT) or ""))
        acknowledged_at = dt_util.parse_datetime(str(acknowledged_at_iso or ""))
        if triggered_at is None or acknowledged_at is None:
            event[ATTR_EMERGENCY_ACKNOWLEDGED_AFTER_SECONDS] = None
            return
        event[ATTR_EMERGENCY_ACKNOWLEDGED_AFTER_SECONDS] = max(
            0,
            int((acknowledged_at - triggered_at).total_seconds()),
        )

    def _outstanding_events(self) -> list[dict[str, Any]]:
        # Dedupe the active summon and any watched emergency receipts so manual ack can clear all of them
        outstanding: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        active = self._active_event_record()
        if active is not None:
            event_id = str(active.get(ATTR_EVENT_ID) or "")
            if event_id:
                seen_ids.add(event_id)
                outstanding.append(active)
        for event in self._watched_events.values():
            event_id = str(event.get(ATTR_EVENT_ID) or "")
            if not event_id or event_id in seen_ids:
                continue
            seen_ids.add(event_id)
            outstanding.append(event)
        return outstanding

    async def _async_cancel_active_receipt(self, active: dict[str, Any]) -> None:
        # Cancel outstanding emergency retries when a local acknowledgment happens first
        receipt = str(active.get(ATTR_PUSHOVER_RECEIPT) or "").strip()
        if not receipt:
            return
        session = async_get_clientsession(self.hass)
        cancel_url = PUSHOVER_RECEIPT_CANCEL_URL.format(receipt=receipt)
        try:
            async with session.post(
                cancel_url,
                data={"token": self._pushover_app_token()},
            ) as response:
                raw = await response.text()
        except Exception as err:
            _LOGGER.warning("Failed to cancel Sub Summon Pushover receipt %s: %s", receipt, err)
            return

        try:
            response_data = json.loads(raw)
        except Exception:
            response_data = {"status": 0, "raw": raw}
        if int(response_data.get("status", 0)) != 1:
            self._debug("failed to cancel receipt %s with response %s", receipt, raw)

    def _trim_history_entries(self) -> None:
        # Keep watched emergencies in retained state until they resolve so SSE clients can reconcile removals
        max_items = self._history_size()
        watched_ids = set(self._watched_events)
        kept: list[dict[str, Any]] = []
        removed: list[dict[str, Any]] = []
        non_watched_kept = 0

        for item in self._history:
            event_id = str(item.get(ATTR_EVENT_ID) or "")
            if event_id in watched_ids:
                kept.append(item)
                continue
            if non_watched_kept < max_items:
                kept.append(item)
                non_watched_kept += 1
                continue
            removed.append(item)

        self._history = kept
        for item in removed:
            self._delete_attachment_file(item.get(ATTR_ATTACHMENT_PATH))

    def _delete_attachment_file(self, attachment_path: Any) -> None:
        # Clean up orphaned attachment files so uploads do not grow without bound
        path_text = str(attachment_path or "").strip()
        if not path_text:
            return
        path = Path(path_text)
        if not path.exists():
            return
        try:
            path.unlink()
        except OSError:
            self._debug("failed to remove attachment file %s", path)

    def _supersede_previous_active(self, new_event_id: str) -> None:
        # Mark the older summon inactive so the UI shows only one pending summon at a time
        active = self._active_event_record()
        if active is None or active.get(ATTR_EVENT_ID) == new_event_id:
            return
        active[ATTR_ACTIVE] = False
        active[ATTR_NEXT_REMINDER_AT] = None
        if active.get(ATTR_DISPOSITION) == "triggered":
            active[ATTR_DISPOSITION] = "superseded"

    def _light_target(self) -> dict[str, Any]:
        target = self._value(CONF_LIGHT_TARGET)
        return target if isinstance(target, dict) else {}

    def _light_entity_ids(self) -> list[str]:
        # Resolve all selected lights once so flashing and restore work across entities areas and devices
        target = self._light_target()
        if not target:
            return []
        registry = er.async_get(self.hass)
        area_registry = ar.async_get(self.hass)
        device_registry = dr.async_get(self.hass)
        entity_ids: set[str] = set()
        raw_entities = target.get(ATTR_ENTITY_ID, [])
        if isinstance(raw_entities, str):
            raw_entities = [raw_entities]
        entity_ids.update(
            entity_id
            for entity_id in raw_entities
            if isinstance(entity_id, str) and entity_id.startswith("light.")
        )
        for area_id in _as_list(target.get("area_id")):
            if area_registry.async_get_area(area_id):
                entity_ids.update(
                    entry.entity_id
                    for entry in er.async_entries_for_area(registry, area_id)
                    if entry.entity_id.startswith("light.")
                )
        for device_id in _as_list(target.get("device_id")):
            if device_registry.async_get(device_id):
                entity_ids.update(
                    entry.entity_id
                    for entry in er.async_entries_for_device(registry, device_id)
                    if entry.entity_id.startswith("light.")
                )
        return sorted(entity_ids)

    def _light_entity_snapshots(self) -> list[LightSnapshot]:
        # Snapshot attributes before flashing so restore can preserve color and brightness
        snapshots: list[LightSnapshot] = []
        for entity_id in self._light_entity_ids():
            state = self.hass.states.get(entity_id)
            if state is not None:
                snapshots.append(LightSnapshot(
                    entity_id, state.state, dict(state.attributes)))
        return snapshots

    async def _flash_lights(self) -> None:
        # Always restore the original light state even if a flash call fails midway through
        snapshot = self._light_entity_snapshots()
        if not snapshot:
            return
        entity_ids = [light.entity_id for light in snapshot]
        flash_data: dict[str, Any] = {
            "brightness": int(
                self._value(CONF_LIGHT_FLASH_BRIGHTNESS)
                or DEFAULT_LIGHT_FLASH_BRIGHTNESS
            )
        }
        color = self._normalize_flash_color(
            self._value(CONF_LIGHT_FLASH_COLOR) or DEFAULT_LIGHT_FLASH_COLOR
        )
        if color is not None:
            flash_data["rgb_color"] = color
        count = max(1, int(self._value(CONF_LIGHT_FLASH_COUNT)
                    or DEFAULT_LIGHT_FLASH_COUNT))
        duration = float(self._value(CONF_LIGHT_FLASH_DURATION)
                         or DEFAULT_LIGHT_FLASH_DURATION)
        try:
            for _ in range(count):
                await self._flash_turn_on(entity_ids, flash_data)
                await asyncio.sleep(duration)
                await self._call_light_service(entity_ids, "turn_off")
                await asyncio.sleep(duration)
        finally:
            await self._restore_lights(snapshot)

    async def _flash_turn_on(self, entity_ids: list[str], flash_data: dict[str, Any]) -> None:
        # Retry without color data because some light platforms reject rgb payloads
        try:
            await self._call_light_service(entity_ids, "turn_on", flash_data)
        except HomeAssistantError:
            fallback = dict(flash_data)
            fallback.pop("rgb_color", None)
            await self._call_light_service(entity_ids, "turn_on", fallback)

    async def _call_light_service(
        self,
        entity_ids: list[str],
        service: str,
        service_data: dict[str, Any] | None = None,
    ) -> None:
        # Skip unavailable lights so one dead device does not break the whole summon flow
        for entity_id in entity_ids:
            if not self._is_light_available(entity_id):
                continue
            await self.hass.services.async_call(
                "light",
                service,
                {ATTR_ENTITY_ID: entity_id, **(service_data or {})},
                blocking=True,
            )

    async def _restore_lights(self, snapshot: list[LightSnapshot]) -> None:
        for light in snapshot:
            await self._restore_light(light)

    async def _restore_light(self, light: LightSnapshot) -> None:
        # Retry restoration because some integrations report unavailable briefly after flashing
        for _ in range(LIGHT_RESTORE_RETRIES):
            if not self._is_light_available(light.entity_id):
                await asyncio.sleep(LIGHT_RESTORE_RETRY_DELAY)
                continue
            if light.state != STATE_ON:
                await self.hass.services.async_call(
                    "light",
                    "turn_off",
                    {ATTR_ENTITY_ID: light.entity_id},
                    blocking=True,
                )
                return
            restore_data = self._restore_turn_on_data(light)
            try:
                await self.hass.services.async_call("light", "turn_on", restore_data, blocking=True)
            except Exception:
                # Drop the first color attribute that failed because restore compatibility varies by light platform
                fallback = dict(restore_data)
                removed = next(
                    (attr for attr in RESTORE_COLOR_ATTRS if attr in fallback), None)
                if removed is None:
                    raise
                fallback.pop(removed, None)
                await self.hass.services.async_call("light", "turn_on", fallback, blocking=True)
            return

    def _is_light_available(self, entity_id: str) -> bool:
        state = self.hass.states.get(entity_id)
        return state is not None and state.state not in {STATE_UNAVAILABLE, STATE_UNKNOWN}

    @staticmethod
    def _restore_turn_on_data(light: LightSnapshot) -> dict[str, Any]:
        # Prefer the original color model because switching models can produce the wrong hue
        restore_data: dict[str, Any] = {ATTR_ENTITY_ID: light.entity_id}
        for attr in RESTORE_BASE_ATTRS:
            if attr in light.attributes:
                restore_data[attr] = light.attributes[attr]
        for attr in RESTORE_COLOR_ATTRS:
            if attr in light.attributes:
                restore_data[attr] = _normalize_restore_value(
                    attr, light.attributes[attr])
                break
        return restore_data

    @staticmethod
    def _normalize_flash_color(value: Any) -> list[int] | None:
        # Clamp flash color values so invalid config data cannot break the light service call
        if not isinstance(value, (list, tuple)) or len(value) != 3:
            return None
        try:
            return [max(0, min(255, int(channel))) for channel in value]
        except (TypeError, ValueError):
            return None


def _as_list(value: Any) -> list[str]:
    # Normalize selectors because Home Assistant may store one or many target values
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str)]
    return []


def _normalize_restore_value(attr: str, value: Any) -> Any:
    # Convert mutable list states back into tuples because light services expect immutable coordinates
    tuple_attrs = {"rgb_color", "rgbw_color",
                   "rgbww_color", "hs_color", "xy_color"}
    if attr in tuple_attrs and isinstance(value, (list, tuple)):
        return tuple(value)
    return value


def _unix_timestamp_to_iso(value: Any) -> str | None:
    # Convert callback timestamps into ISO strings so the rest of the integration can stay consistent
    try:
        timestamp = int(value)
    except (TypeError, ValueError):
        return None
    if timestamp <= 0:
        return None
    return dt_util.utc_from_timestamp(timestamp).isoformat()
