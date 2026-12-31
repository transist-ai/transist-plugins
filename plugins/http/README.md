# `http`

The supplied demo requires [Transist v0.3.0 and reviewed grants](../../docs/compatibility.md#review-authority-before-use).

Status: experimental. Package version: `0.2.0`.

`http` is a generic outbound HTTP/S `process` plugin for one-off REST-style
calls from Transist workflows without authoring a service-specific client
plugin.

## Runtime Capabilities And Endpoints

- Adapter: `process`.
- Capability grants: adapter invoke, `plugin:http@0.2.0` load, and selected `action:http@0.2.0/{request|download}` invoke.
- Secrets: optional `HTTP_SECRET_1` through `HTTP_SECRET_8`, delivered only when referenced by the action.
- Filesystem: declare a writable workflow workspace for durable downloads; `run://` destinations are invocation-private scratch.
- Endpoints: each action supplies a URL. See the runtime compatibility limits below.

## Current Scope

This package ships `request` and `download` actions with a fail-closed network
policy model:

- `mode: loopback` requires explicit literal loopback IPs and ports for both actions
- `mode: none` denies all outbound calls
- the legacy `allowlist` mode checks hosts and optional ports in the plugin
- absent policy or `mode: any` is denied unless the optional inherited `HTTP_ALLOW_ANY=1` is set; leave it unset. It cannot override `none` or `loopback`
- direct modes ignore proxies, pin a validated IP and revalidate bounded redirects
- `managed` requires matching runtime `HTTPS_PROXY` and `https_proxy` secrets, verified TLS and exact host/port. The broker resolves the host. Both actions reject redirect following, proxy headers and caller-supplied Host or framing headers
- secret-backed headers are supplied through the fixed `HTTP_SECRET_1..8` slot pool
- downloads stream to a temp file, enforce a hard byte cap, verify optional `sha256`, and atomically move into a workspace-relative destination or invocation-local `run://...`
- `SIGTERM` cancellation closes the active socket and removes partial downloads before exit

The package is intentionally not a proxy, not a per-API SDK, and not a generic
local filesystem or execution surface.

The external `http_demo@0.2.0` pins `http@0.2.0` and requests a managed
tunnel only to `httpbin.org:443`. Runtime #117 cannot run it.

### Local loopback

Version `0.1.0` rejected all loopback policies. Version `0.2.0` supports
the following effective policy for a local service on port 8080:

```yaml
network:
  mode: loopback
  allow_hosts: ["127.0.0.1"]
  allow_ports: [8080]
  tls_required: false
```

Both lists must be nonempty. Every host must be a literal loopback IP
(`127.0.0.0/8` or `::1`), without a zone, scheme or port. Use brackets
around IPv6 in the URL only. Names such as `localhost` are denied. Each
allowed IP may use any listed integer port (1–65535). Default HTTP and
HTTPS ports must also be listed. Set `tls_required: true` to require HTTPS.

The plugin checks every numeric address and pins each socket to the exact
IP and port. It rejects custom `Host` headers and cross-origin redirects.
Same-origin redirects repeat the checks. `max_redirects` accepts 1–5;
zero or omission uses five. These endpoint checks run inside the plugin.
Linux private loopback cannot reach host listeners. The installed test
binds its own peer inside the plugin namespace. macOS shares host loopback.

## Actions

- `request`
- `download`

## `request`

Send a one-off HTTP request with bounded headers, timeout, and response size.

Supported inputs include:

- `method`: `GET`, `POST`, `PUT`, `PATCH`, `DELETE`, `HEAD`
- `url`: `https` by default; `http` only for loopback hosts
- `headers`, `query`
- `json` or `body_text`
- `secret_headers`: maps a declared secret slot to an outbound header
- `timeout_ms`, `max_response_bytes`, `expected_status`, `secret_refs`

The action returns `status_code`, bounded response `headers`, parsed `json` or
decoded `text` when possible, `body_bytes`, `truncated`, and `url_final`.

## `download`

Download a response body into a workspace-relative file (durable) or `run://` scratch (invocation-local).

Supported inputs include:

- `method`: `GET` or `POST`
- `url`: `https` by default; `http` only for loopback hosts
- `headers`, `query`, `secret_headers`
- `dest`: ordinary workspace-relative path, e.g. `downloads/data.bin`, or `run://...` for scratch only. Absolute paths, other schemes, and paths escaping the selected root (including symlinks) are rejected.
- `max_bytes`: default and hard cap `25 MiB`
- `sha256`: optional expected checksum
- `timeout_ms`, `secret_refs`

The action returns the final `path`, written byte count, `content_type`, final
`sha256`, `truncated` (always `false` on success), and `url_final`. Successful
downloads emit a `download.json` metadata artifact. The actual binary bytes stay
in the workspace, accessible to later steps; they are never decoded into an
inline APP hint. The runtime promotes the metadata hint into execution-scoped
storage. It does not promote arbitrary files written into scratch or scan the
artifact directory for unreported files. `run://` bytes and their returned path
expire after the invocation. Use a declared `workspace: {path: ..., access: full}`
and a relative `dest` for durable data, and compare the saved bytes with `sha256`.

## Secret Header Slots

Workflows map any needed secret to one of these optional slots:

- `HTTP_SECRET_1`
- `HTTP_SECRET_2`
- `HTTP_SECRET_3`
- `HTTP_SECRET_4`
- `HTTP_SECRET_5`
- `HTTP_SECRET_6`
- `HTTP_SECRET_7`
- `HTTP_SECRET_8`

`secret_headers` then chooses which slot becomes which outbound header, for
example `Authorization: Bearer {value}`.

## Governance

- adapter: `process`
- provider kind: `external`
- `--local-only` should deny workflow dispatch before the plugin runs

## Known Limitations

- the plugin consumes runtime-forwarded `request.policy.network`; managed policy belongs only on the step
- The process sandbox can restrict traffic to loopback. In that mode it
  cannot enforce individual endpoints like the runtime HTTP adapter.
- the secret-header pool is fixed at eight slots per call
- oversize downloads map to `validation_error` because the canonical APP set does not currently expose a dedicated resource-limit code

## Verification

Unit schema checks require Python's `jsonschema` package. The offline E2E
requires an explicit `TRANSIST_BIN`, disposable storage in
`TRANSIST_FIXTURE_BASE` and a working native sandbox. Use the
[Transist v0.3.0 CLI](../../docs/compatibility.md#public-runtime-baseline).
The fixture exercises both actions and redirects against a local test server.

```bash
python3 plugins/http/tests/smoke.py
python3 -m unittest discover -s plugins/http/tests -p 'test_*.py'
python3 plugins/http/tests/e2e.py
```
