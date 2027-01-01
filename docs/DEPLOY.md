# Deploying RIGVERSE-Blood

RIGVERSE-Blood is a single native binary: it serves the Forge / Studio /
Showcase frontend and the JSON API from one process, and stores everything
(catalog, prices, builds, sessions) in one SQLite file. There is no separate
database server, cache, or static-asset host to run.

> **Read the caveats first.** Blood is early pre-alpha, authentication is
> still a stub, and seed prices are estimates. See
> [Honest caveats](#honest-caveats) before putting this on the public
> internet.

## Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `PORT` | `4000` | HTTP port the server listens on. Most PaaS hosts inject this; leave it unset locally. |
| `RIGVERSE_DB` | `rigverse.db` (Docker image: `/data/rigverse.db`) | Path of the SQLite database file. Created and seeded on first boot; parent directory must exist and be writable. |
| `AMAZON_AFFILIATE_TAG` | _(unset)_ | Amazon Associates tag appended to Amazon buy links when affiliate links are enabled. Leave unset until the Associates account is approved and the disclosure below is live. |
| `FLIPKART_AFFILIATE_ID` | _(unset)_ | Flipkart affiliate ID appended to Flipkart buy links when affiliate links are enabled. Leave unset until approved. |

No other configuration is required. There are no secrets to generate for the
current auth stub — which is itself one of the caveats below.

## Run locally

Requires the Blood 0.0.28 toolchain (in the author's workspace:
`~/workspace/blood-hello/.blood/bin/blood`; upstream:
<https://github.com/anomalyco/blood>).

```sh
blood pkg lock        # resolve http / sql / sql.sqlite packages
blood check           # type-check
blood test            # test suite
blood run rigverse.app.main
# Rigverse API listening on port 4000 (db: rigverse.db)
```

Then open <http://127.0.0.1:4000/>. `GET /health` returns
`{"status":"ok",...}`.

To run a built binary instead of the interpreter-style `blood run`:

```sh
blood build rigverse.app.main -o rigverse-blood
PORT=4000 RIGVERSE_DB=./rigverse.db ./rigverse-blood
```

Delete the database file to reseed the catalog from scratch (this also
deletes every saved build and session).

## Docker

The `Dockerfile` is multi-stage: a builder stage compiles the native binary
with the Blood toolchain, and a slim runtime stage runs it as a non-root
user with the database on a `/data` volume and a `/health` healthcheck.

Blood is pre-alpha and does not yet publish a pinned toolchain image or
release tarball this repo can depend on, so the builder takes the toolchain
location as a build argument. Point it at a tarball containing a `blood`
executable (at the archive root, under `bin/`, or under `.blood/bin/`):

```sh
docker build \
  --build-arg BLOOD_TARBALL_URL=<url-to-blood-0.0.28-linux-tarball> \
  --build-arg BLOOD_SHA256=<optional-sha256-of-that-tarball> \
  -t rigverse-blood .

docker run --rm -p 4000:4000 -v rigverse-data:/data rigverse-blood
curl http://127.0.0.1:4000/health
```

Notes:

- The named volume (`rigverse-data` above) is what makes builds survive
  container replacement. Without it, every new container reseeds.
- Override `PORT` / `RIGVERSE_DB` with `-e` if needed; if you change
  `RIGVERSE_DB`, keep it inside the mounted volume.
- If upstream Blood packaging changes, only the toolchain-install step in
  the builder stage should need adjusting.

## VPS with systemd

Build the binary on the server (or copy a binary built for the same
architecture/libc), then run it under systemd behind a reverse proxy
(Caddy/Nginx) for TLS. The server itself speaks plain HTTP and binds
locally by default in the Blood `http` package, so do not expose it
directly without a proxy.

```sh
sudo useradd --system --home-dir /var/lib/rigverse --shell /usr/sbin/nologin rigverse
sudo mkdir -p /var/lib/rigverse
sudo chown rigverse:rigverse /var/lib/rigverse
sudo install -m 0755 rigverse-blood /usr/local/bin/rigverse-blood
```

`/etc/systemd/system/rigverse-blood.service`:

```ini
[Unit]
Description=RIGVERSE-Blood
After=network.target

[Service]
User=rigverse
Group=rigverse
WorkingDirectory=/var/lib/rigverse
Environment=PORT=4000
Environment=RIGVERSE_DB=/var/lib/rigverse/rigverse.db
# Environment=AMAZON_AFFILIATE_TAG=
# Environment=FLIPKART_AFFILIATE_ID=
ExecStart=/usr/local/bin/rigverse-blood
Restart=on-failure
RestartSec=3
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ReadWritePaths=/var/lib/rigverse

[Install]
WantedBy=multi-user.target
```

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now rigverse-blood
curl http://127.0.0.1:4000/health
```

Point your reverse proxy at `127.0.0.1:4000` and terminate TLS there.

## Fly.io / Render notes

Both platforms work from the `Dockerfile`, with the same toolchain caveat:
the image build needs `BLOOD_TARBALL_URL` supplied as a build argument /
build-time variable, because there is no pinned upstream Blood image yet.

- **Port:** both platforms inject `PORT`; the server already honours it.
  Do not hard-code 4000 in platform config.
- **Persistence is the sharp edge.** The SQLite file must live on a
  persistent volume, or every deploy/restart reseeds and saved builds
  vanish:
  - Fly.io: create a volume (`fly volumes create rigverse_data`), mount it
    at `/data` in `fly.toml`, and keep a single machine — SQLite on a
    volume is single-writer, so do not scale to multiple machines sharing
    one database file.
  - Render: attach a persistent disk mounted at `/data` (paid instances);
    on the free/ephemeral filesystem the database resets on every deploy.
- **Health checks:** point the platform health check at `GET /health`.
- **Build time:** native Blood compilation plus LLVM is slow; expect the
  first image build to take minutes, and cache the toolchain layer if your
  platform allows it.

## Backups

All state is the single SQLite file at `RIGVERSE_DB` (plus its `-wal` /
`-shm` companions while running). To back up safely, either stop the
server first, or use SQLite's online backup so the WAL is handled
correctly:

```sh
sqlite3 /data/rigverse.db ".backup /backups/rigverse-$(date +%F).db"
```

Restore by stopping the server, replacing the database file with the
backup (removing any stale `rigverse.db-wal` / `rigverse.db-shm`), and
starting it again. Test restores before you need them; a backup of a
pre-alpha app's database is only as good as its last verified restore.

## Affiliate disclosure

If `AMAZON_AFFILIATE_TAG` / `FLIPKART_AFFILIATE_ID` are set and buy links
earn commission, the site must say so clearly, near the links and in a
persistent footer/about page — for Amazon Associates this disclosure is a
program requirement, not a courtesy. Suggested wording:

> RIGVERSE may earn a commission on qualifying purchases made through
> links on this site, at no extra cost to you. Prices shown are estimates
> unless marked as live-checked; always confirm the final price on the
> store's page before buying.

Do not enable affiliate tags before the accounts are approved, the
disclosure is live, and prices are honestly labelled (estimate vs.
live-checked) — mislabelled prices plus affiliate links is exactly the
combination that gets accounts terminated.

## Honest caveats

- **Blood is early pre-alpha** (0.0.28). The language, package catalog,
  `http`/`sql` packages, and toolchain packaging can all change without
  notice; TLS/crypto in the ecosystem are unaudited. Pin the toolchain
  version you build with and expect breakage on upgrades.
- **Auth is a stub.** The API keeps the original behaviour where the
  Bearer token value *is* the user id. Anyone can impersonate any user,
  including reading/deleting their builds. Do not treat saved builds as
  private, and do not deploy this as a multi-user production service
  until real authentication (password hashing, signed sessions, ownership
  checks on writes) lands.
- **Prices are estimates.** The seeded catalog prices are curated
  development estimates, labelled `estimate` / freshness `UNKNOWN`, not
  live-scraped store prices. Do not present them to users as live.
- **Single-node by design.** SQLite + whole-store write-through sync is
  correct at catalog scale for one process. It is not a horizontally
  scalable database; run one instance per database file.
- **No built-in TLS, rate limiting, or admin UI.** Terminate TLS at a
  reverse proxy, and assume every API route is reachable by anyone who
  can reach the port.
- **3D view is a stylized procedural preview**, not manufacturer models.
