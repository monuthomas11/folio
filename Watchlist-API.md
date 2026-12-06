# Folio Watchlist API

Version: `v1`  
Status: active  
Last updated: 2026-09-03

This document is the integration reference for Folio watchlist endpoints. The external write API is intended for server-to-server applications such as importers, automation services, and internal tools.

## Base URL

Use the public URL of the deployed FastAPI backend:

```text
https://<folio-api-host>
```

FastAPI also publishes the generated interactive reference at `/docs` and the OpenAPI document at `/openapi.json`.

## Authentication

### Get a Folio JWT

Use the JWT returned by registration or login as `<folio-jwt>` in the API-key management requests. Registration also logs the new user in by returning a JWT immediately.

For an existing account:

```bash
curl -X POST https://<folio-api-host>/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"you@example.com","password":"<password>"}'
```

For a new account:

```bash
curl -X POST https://<folio-api-host>/auth/register \
  -H "Content-Type: application/json" \
  -d '{"name":"Your Name","email":"you@example.com","password":"<password>"}'
```

Both endpoints return a response like this:

```json
{
  "access_token": "<folio-jwt>",
  "token_type": "bearer",
  "user": {
    "id": "uuid",
    "email": "you@example.com",
    "name": "Your Name",
    "createdAt": "2026-09-03T10:00:00Z"
  }
}
```

Copy the `access_token` value into the `Authorization: Bearer <folio-jwt>` header when creating, listing, or revoking an API key. JWTs expire according to `ACCESS_TOKEN_EXPIRE_MINUTES` (30 minutes by default), so obtain a fresh JWT by logging in again when needed.

### External integrations

External applications authenticate with a per-user API key in the `X-Folio-API-Key` header:

```http
X-Folio-API-Key: folio_wk_<secret>
```

Keys are created with a normal Folio JWT and are scoped to the user who created them. They can be managed in the Folio UI at `/profile` under **Developer access**, or through the endpoints below. The raw key is returned only in the create response; Folio stores only a SHA-256 hash and a short display prefix.

Create a key:

```bash
curl -X POST https://<folio-api-host>/auth/api-keys \
  -H "Authorization: Bearer <folio-jwt>" \
  -H "Content-Type: application/json" \
  -d '{"name":"Ideas importer"}'
```

The response contains `key`, `keyPrefix`, `id`, `name`, `createdAt`, `lastUsedAt`, and `revokedAt`. Store `key` immediately in a server-side secret manager. It cannot be recovered from Folio later.

List key metadata:

```bash
curl https://<folio-api-host>/auth/api-keys \
  -H "Authorization: Bearer <folio-jwt>"
```

Revoke a key:

```bash
curl -X DELETE https://<folio-api-host>/auth/api-keys/<key-id> \
  -H "Authorization: Bearer <folio-jwt>"
```

Revocation is a soft delete: the key stops authenticating but its masked metadata remains visible. To permanently delete a revoked key from the list:

```bash
curl -X DELETE https://<folio-api-host>/auth/api-keys/<key-id>/permanent \
  -H "Authorization: Bearer <folio-jwt>"
```

This returns `204` for a revoked key. Attempting permanent deletion while a key is active returns `409`; revoke it first. Permanent deletion cannot be undone.

### Internal application endpoints

The existing application endpoints under `/watchlist` use the normal JWT header:

```http
Authorization: Bearer <folio-jwt>
```

Do not send API keys in query parameters, URL paths, cookies, browser source, or client-side environment variables.

## External endpoint

### Add one item

`POST /api/v1/watchlist`

Creates one watchlist item for the API-key owner, including zero or more levels. Symbols are normalized to uppercase. A user can have only one item for a symbol.

Request:

```json
{
  "symbol": "INFY",
  "notes": "Imported from the research queue",
  "levels": [
    {
      "kind": "entry",
      "label": "Breakout entry",
      "lowerPrice": 1400,
      "upperPrice": 1450
    },
    {
      "kind": "target",
      "label": "First target",
      "lowerPrice": 1650
    }
  ]
}
```

Example:

```bash
curl -X POST https://<folio-api-host>/api/v1/watchlist \
  -H "X-Folio-API-Key: folio_wk_<secret>" \
  -H "Content-Type: application/json" \
  -d '{"symbol":"INFY","notes":"Imported from the research queue","levels":[{"kind":"entry","label":"Breakout entry","lowerPrice":1400,"upperPrice":1450},{"kind":"target","label":"First target","lowerPrice":1650}]}'
```

Success: `201 Created`

```json
{
  "id": "uuid",
  "symbol": "INFY",
  "notes": "Imported from the research queue",
  "currentLtp": null,
  "lastUpdated": null,
  "createdAt": "2026-09-03T10:00:00Z",
  "updatedAt": "2026-09-03T10:00:00Z",
  "levels": [
    {
      "id": "uuid",
      "kind": "entry",
      "label": "Breakout entry",
      "lowerPrice": 1400,
      "upperPrice": 1450,
      "sortOrder": 0,
      "conditionMet": false,
      "createdAt": "2026-09-03T10:00:00Z",
      "updatedAt": "2026-09-03T10:00:00Z"
    }
  ]
}
```

This operation does not fetch market data and does not create a price alert until a user explicitly refreshes prices through the Folio application.

## Request contract

All JSON field names use camelCase. Unknown fields are rejected.

| Field | Type | Required | Rules |
|---|---|---:|---|
| `symbol` | string | yes | 1–20 characters; letters, digits, `&`, `.`, `_`, and `-`; normalized to uppercase |
| `notes` | string or null | no | Maximum 5,000 characters |
| `levels` | array | no | Maximum 50 entries; defaults to `[]` |

Each level:

| Field | Type | Required | Rules |
|---|---|---:|---|
| `kind` | string | yes | `entry`, `target`, `stop-loss`, or `invalidation` |
| `label` | string or null | no | Maximum 100 characters |
| `lowerPrice` | number | yes | Finite positive number |
| `upperPrice` | number or null | no | Finite positive number greater than or equal to `lowerPrice` |

A missing `upperPrice` means a point level. Supplying both prices creates an inclusive price zone. Empty level lists are valid.

## Existing authenticated watchlist endpoints

These endpoints are used by the Folio web application and require a JWT.

| Method | Path | Purpose | Success |
|---|---|---|---:|
| `GET` | `/watchlist` | List the current user’s items, newest first, with levels by `sortOrder` | `200` |
| `POST` | `/watchlist` | Add an item using the request contract above | `201` |
| `PUT` | `/watchlist/{id}` | Replace item notes, symbol, and the complete level list transactionally | `200` |
| `DELETE` | `/watchlist/{id}` | Delete the item, levels, and watchlist alerts | `204` |
| `POST` | `/watchlist/fetch-price/{symbol}` | Fetch and evaluate one owned symbol | `200` |
| `POST` | `/watchlist/fetch-all` | Fetch each distinct owned symbol once and evaluate successful results | `200` |

The external API intentionally exposes only the add operation. This limits the blast radius of an integration key. Use the normal JWT-protected endpoints for management or build a separately scoped capability if future integrations require read/update/delete access.

## Price and alert behavior

Price refresh is always manual. A refresh updates `currentLtp` and `lastUpdated`, then evaluates each level:

| Level | Point condition | Zone condition |
|---|---|---|
| `entry` | LTP ≤ lower price | lower price ≤ LTP ≤ upper price |
| `target` | LTP ≥ lower price | lower price ≤ LTP ≤ upper price |
| `stop-loss` | LTP ≤ lower price | lower price ≤ LTP ≤ upper price |
| `invalidation` | LTP ≤ lower price | lower price ≤ LTP ≤ upper price |

An alert is created only when a level changes from not triggered to triggered. Dismissing an alert does not create another alert while the condition remains true. A later refresh must observe the condition as false before a re-entry can alert again.

Watchlist alerts appear through the combined endpoints:

- `GET /alerts`
- `GET /alerts?include_dismissed=true`
- `PUT /alerts/{id}/dismiss`
- `GET /dashboard`

Watchlist alerts have `holdingId: null`, plus `watchlistItemId` and `watchlistLevelId`. Their kinds are `entry-reached`, `target-reached`, `stop-loss-hit`, and `invalidation-hit`.

## HTTP errors

| Status | Meaning | Typical response detail |
|---:|---|---|
| `401` | Missing, invalid, or revoked authentication | `Invalid API key` |
| `404` | Requested item or key is not owned by the caller | `Watchlist item not found` |
| `409` | The user already watches the symbol | `That symbol is already on your watchlist` |
| `413` | Request body exceeds the configured limit | `Request body is too large` |
| `422` | Invalid JSON shape, unsupported symbol, unknown field, invalid level, or invalid price | FastAPI validation details |
| `429` | Per-IP or per-key rate limit exceeded | `Rate limit exceeded. Try again later.` |

Clients should treat `409` as a deterministic duplicate rather than retrying unchanged. Retry `429` only after the `Retry-After` response header. Do not automatically retry `422` or `401`.

## Security and deployment requirements

- Use HTTPS for the deployed backend. API keys are bearer credentials: possession grants the ability to add items for that user.
- Keep keys in a server-side secret manager and rotate them by revoking the old key and creating a new one.
- Never put a key in a URL, source repository, browser bundle, frontend `.env` file, analytics event, or application log.
- The endpoint accepts JSON and returns JSON; it does not render submitted text as HTML. React’s normal escaped rendering must be preserved if notes or labels are displayed in another client.
- SQL access uses SQLAlchemy bound parameters; submitted symbols and notes are never concatenated into SQL.
- Payload strings and level count are bounded, unknown JSON fields are rejected, and prices must be finite and positive.
- The API applies per-IP and per-key in-memory rate limits. For multiple production workers or a multi-instance deployment, add a shared gateway/WAF rate limit as well.
- Configure the reverse proxy/load balancer to enforce HTTPS and an equivalent request-size limit. Do not broaden CORS to `*` to support browser integrations; browser clients should call their own backend proxy so the key remains secret.

## Change management

When changing this API:

1. Update the Pydantic schemas and route implementation.
2. Add or update backend tests in `backend/tests/test_external_watchlist_api.py`.
3. Update this document’s version, date, request/response examples, and error table.
4. Preserve existing field meanings and response fields for backward compatibility.
5. Introduce a new `/api/v2` prefix for breaking changes; keep `/api/v1` stable during migration.
6. Run `backend\.venv\Scripts\python.exe -m pytest tests -q` and inspect `/openapi.json`.

Implementation source of truth:

- Routes: `backend/app/routers/integrations.py`, `backend/app/routers/auth.py`, and `backend/app/routers/watchlist.py`
- Authentication: `backend/app/security.py`
- Schemas: `backend/app/schemas.py`
- Persistence: `backend/app/models.py`
- Configuration: `backend/app/config.py` and `backend/.env.example`
- Tests: `backend/tests/test_external_watchlist_api.py`
