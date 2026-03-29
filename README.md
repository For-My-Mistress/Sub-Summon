# Sub Summon for Home Assistant

HACS-ready Home Assistant custom integration for a summon workflow with a browser UI, optional token-protected API endpoints, direct Pushover delivery, light flashing, and acknowledgment tracking.

## Features

- Hosts a browser summon page at `/api/sub_summon/web` with JWT-based web login
- Accepts external `POST` requests for summon and acknowledge actions
- Sends summons directly through the Pushover Message API
- Supports Pushover priorities, per-priority sounds, and image attachments
- Optionally flashes selected lights, then restores their prior state
- Keeps one active summon pending until it is acknowledged
- Re-sends reminder notifications every 5 minutes until acknowledged
- Tracks multiple emergency Pushover receipts and persists the watch list across reloads and reboots
- Applies cooldowns and burst rate limiting
- Stores summon history and exposes state through Home Assistant entities

## HACS install

1. In HACS, open `Integrations`
2. Add this repository as a custom repository
3. Set the category to `Integration`
4. Install `Sub Summon`
5. Restart Home Assistant
6. Add the integration from `Settings -> Devices & Services`

## Configuration

The config flow asks for:

- `Pushover app token`
- `Pushover user key`
- `Pushover device`
- `Pushover sound for lowest`
- `Pushover sound for low`
- `Pushover sound for normal`
- `Pushover sound for high`
- `Pushover sound for emergency`
- `Enable web page`
- `Web username`
- `Web password`
- `Notification title`
- `Message template`
  Default: `{{ message }}`
- `External API token`
- `Cooldown seconds`
- `Rate limit window seconds`
- `Max triggers per window`
- `History size`
- `Light target`
- `Flash lights`
- `Flash count`
- `Flash brightness`
- `Flash duration`
- `Flash color`
- `Debug logging`

`Enable web page` must be on and both `Web username` plus `Web password` must be set before the browser page is available.

## Endpoints

### Browser summon page

`GET /api/sub_summon/web`

When enabled, this serves a summon page with an in-page login form backed by the configured web username and password.

The page includes:

- JWT-based browser auth stored in local storage
- automatic token renewal before expiry
- a logout button
- a command textarea
- a priority selector
- an optional image attachment picker for Pushover notifications
- AJAX submit with toast feedback
- automatic emergency watch recovery after reloads when outstanding receipts still exist

Supporting auth endpoints:

- `POST /api/sub_summon/web/login`
- `POST /api/sub_summon/web/refresh`

The page submits to the same summon runtime as the API and Home Assistant services.

### Browser status snapshot

`GET /api/sub_summon/status`

Returns the current browser-facing summon status, including the active summon, watched emergency events, and recent history used by the web UI to reconcile acknowledgments.

### Browser status stream

`GET /api/sub_summon/status/stream`

Server-sent events endpoint used by the browser page while there are watched emergency events. The page disconnects automatically when the watched list becomes empty.

### Browser page icon

`GET /api/sub_summon/icon.png`

Serves the current page icon image with a 1 hour cache.

### Generic trigger

`POST /api/sub_summon/trigger`

Auth:

- `Authorization: Bearer <api_token>`
- `X-sub-Token: <api_token>`

Accepted body formats:

- JSON
- plain text
- form-urlencoded
- multipart form data

Recognized message fields:

- `text`
- `message`
- `content`

Other supported fields:

- `priority`
- `source`
- `attachment`

If the message is blank, the integration uses the fallback summon text:

`You are summoned. Report immediately.`

Example:

```bash
curl -X POST "https://YOUR_HOME_ASSISTANT_HOST/api/sub_summon/trigger" \
  -H "Authorization: Bearer YOUR_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "text": "Come upstairs please",
    "priority": "normal",
    "source": "web"
  }'
```

Success and rejection responses are JSON and include:

- `ok`
- `disposition`
- `message`
- `source`
- `event_id` when accepted
- `cooldown_until` when blocked by cooldown
- `rate_limited_until` when blocked by rate limiting

### Acknowledge

`POST /api/sub_summon/acknowledge`

Uses the same token auth as `/api/sub_summon/trigger`

Optional body fields:

- `acknowledged_by`
- `source`

Example:

```bash
curl -X POST "https://YOUR_HOME_ASSISTANT_HOST/api/sub_summon/acknowledge" \
  -H "Authorization: Bearer YOUR_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "acknowledged_by": "Sub",
    "source": "web"
  }'
```

## Behavior

### Acknowledgment and reminders

Only one summon is active at a time. When a summon is accepted:

- it becomes the active summon
- non-emergency reminders are sent every 5 minutes until it is acknowledged
- emergency summons rely on Pushover emergency retries plus the receipt callback flow
- reminders resend the notification only
- light flashing happens on the initial summon, not on reminders

Acknowledgment can happen through:

- `sub_summon.acknowledge`
- `POST /api/sub_summon/acknowledge`
- the `Acknowledge` button entity in Home Assistant

Emergency watch cleanup can happen through:

- the `Clear Watched Emergencies` button entity in Home Assistant

### Cooldown and rate limiting

Summons can be rejected for:

- `cooldown`
- `rate_limited`

Those rejections include the next allowed timestamp in the response payload.

## Pushover support

Supported priority labels:

- `lowest`
- `low`
- `normal`
- `high`
- `emergency`

They map to Pushover priorities:

- `lowest` -> `-2`
- `low` -> `-1`
- `normal` -> `0`
- `high` -> `1`
- `emergency` -> `2`

Per-priority sounds are sent through Pushover's `sound` field.

Emergency summons also send:

- `retry: 30`
- `expire: 300`
- `callback: https://YOUR_HOME_ASSISTANT_HOST/api/sub_summon/pushover/callback?token=...`

Emergency receipt behavior:

- Pushover returns a `receipt` for emergency messages
- Pushover calls the callback URL when the notification is acknowledged in the app
- the integration stores watched emergency receipts in Home Assistant storage so they survive page reloads and Home Assistant restarts
- the browser page reconnects to `/api/sub_summon/status/stream` only while there are watched emergency events
- using the Home Assistant acknowledge action cancels the active emergency receipt retries early
- using the `Clear Watched Emergencies` button cancels all watched emergency receipt retries and clears the persisted watch list

Image attachments:

- are supported for Pushover notifications
- must be image files
- can be uploaded up to 25 MB
- are automatically resized and recompressed to fit Pushover's 5 MB attachment limit
- are supported from the browser page and trigger API

## Home Assistant services

### `sub_summon.trigger`

- `message`
  Optional. Blank values fall back to the default summon message
- `priority`
  Optional. Supported values: `lowest`, `low`, `normal`, `high`, `emergency`
- `source`
  Optional

### `sub_summon.test_actions`

- `message`
  Optional

### `sub_summon.acknowledge`

- `acknowledged_by`
  Optional
- `source`
  Optional

## Home Assistant entities

- Sensor: `Last Summon`
- Binary sensor: `Pending Acknowledgment`
- Button: `Test Actions`
- Button: `Acknowledge`
- Button: `Clear Watched Emergencies`

Useful entity attributes include:

- `message`
- `source`
- `disposition`
- `triggered_at`
- `acknowledged_at`
- `acknowledged_by`
- `next_reminder_at`
- `reminder_count`
- `history`

## Home Assistant events

- `sub_summon_triggered`
- `sub_summon_acknowledged`

Triggered event payloads include the summon details such as message, source, event id, priority, and pending acknowledgment state.

## Notification templating

The message template is rendered inside Home Assistant. Common payload fields include:

- `message`
- `source`
- `event_id`
- `triggered_at`
- `pending_ack`
- `priority`
- `next_reminder_at`
- `reminder_count`

Reminder notifications also include:

- `reminder`

Example:

```jinja
Summon from {{ source }}: {{ message }}
```
