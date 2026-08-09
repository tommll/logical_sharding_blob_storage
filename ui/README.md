# Blob Console

A standalone web UI for the logical sharding blob gateway. It is a separate app —
it ships as its own container and talks to the gateway purely over its HTTP API,
so the gateway stays a headless service.

No build step, no bundler, no `node_modules`: three static files served by nginx.

```
ui/
├── Dockerfile      # nginx + the static files
├── nginx.conf      # serves the app, proxies /gateway/ -> the gateway
└── public/
    ├── index.html
    ├── styles.css
    └── app.js
```

## Run it

Included in the root `docker-compose.yml`:

```bash
docker-compose up -d
open http://localhost:3000
```

## What you can do

- **Browse buckets** — every bucket holding objects, with object count and size
- **Create a bucket** — type a name, upload a file into it (buckets are implicit)
- **Upload** — file picker or drag-and-drop, many files at once, with progress
- **Browse objects** — key, size, **which shard it landed on**, last modified,
  prefix filter and pagination
- **Download / copy URL / delete** per object
- **Watch the sharding work** — the shard panel shows each storage account's share
  of stored objects, capacity use, and circuit-breaker state, refreshed every 20s

## How it reaches the gateway

The console calls `/gateway/...` on its own origin, and nginx proxies that to the
gateway container. No CORS setup, no host name baked into the JavaScript.

Point it at a different gateway by setting `GATEWAY_URL` on the container:

```yaml
ui:
  environment:
    GATEWAY_URL: http://my-gateway.internal:8000
```

Or, without touching the container, click the **gateway** chip in the header and
enter a base URL (stored in `localStorage`). That path is cross-origin, so the
gateway must allow the console's origin — set `CORS_ORIGINS` on the gateway
(default `*`).

## Developing

`ui/public` is bind-mounted into the container, so edit a file and reload the
browser. You can also open `ui/public/index.html` straight off disk — it then
defaults to `http://localhost:8000` for the gateway.

## Gateway endpoints it uses

| Call | Purpose |
| --- | --- |
| `GET /health` | header status pill |
| `GET /api/overview` | totals, buckets, per-shard usage and circuit state |
| `GET /{bucket}/?prefix=&max_keys=&continuation-token=` | object listing |
| `PUT /{bucket}/{key}` | upload (multipart field `file`) |
| `GET /{bucket}/{key}` | download |
| `DELETE /{bucket}/{key}` | delete |
