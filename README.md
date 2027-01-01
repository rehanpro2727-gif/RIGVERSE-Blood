# RIGVERSE-Blood

Gaming setup web with interactive and 3D models of PC — rewritten in
[Blood](https://github.com/anomalyco/blood).

This is a new repository for the Blood rewrite of
[RIGVERSE](https://github.com/rehanpro2727-gif/RIGVERSE). The original
TypeScript repository is untouched; all rewrite work lands here.

> Blood is early pre-alpha. This rewrite is a learning / prototype track,
> not a production replacement yet.

## Status

Six slices landed, all covered by Blood tests:

1. **Core logic** — compatibility, pricing, totals.
2. **Catalog + API** — seeded catalog and a Blood HTTP API mirroring the
   original Express routes.
3. **Persistence** — SQLite file storage; data survives restarts.
4. **Frontend** — Forge / Studio / Showcase served by Blood at `/`.
5. **3D view** — procedural PC preview in the Forge; parts appear in
   the case as selected, drag to orbit, scroll to zoom.
6. **Parity pack** — 60-product catalog, Argon2id auth, budget
   presets, price alerts, share links, shop pack, grouped checkout
   with buy links, 3D click-to-inspect, live-price scraper tool,
   Docker/CI/deploy docs.

| Blood file | Ported from (original RIGVERSE) | What it does |
| --- | --- | --- |
| `core/types.blood` | `shared/src/types/*`, `apps/web/src/models/*` | Categories, sockets, RAM gens, form factors, component specs, build shape |
| `core/compat.blood` | `apps/web/src/lib/engine/check.ts` | All 10 compatibility rules, overall PASS/WARN/FAIL, score |
| `core/pricing.blood` | `apps/web/src/lib/pricing/*`, `apps/web/src/models/price.ts` | Price freshness, seller aggregation (best landed price), INR parsing, slugify, product-id resolution |
| `core/totals.blood` | `apps/web/src/lib/totals.ts` | Build totals fold, best-price line split, Indian-format INR |
| `catalog/catalog.blood` | `apps/api/prisma/schema.prisma`, `apps/web/src/lib/catalog.ts` | Product/seller/build/session records, seeded catalog (24 products, 5 sellers, 72 price records), price snapshots, catalog entries |
| `api/router.blood` | `apps/api/src/controllers/*`, `apps/api/src/routes/*` | Pure request router: every original route, validation, `{success, data, meta}` envelope |
| `catalog/persistence.blood` | `apps/api/prisma/schema.prisma`, Prisma client | SQLite tables, load/seed on startup, write-through save after mutations |
| `api/server.blood` | `apps/api/src/app.ts`, `apps/api/src/index.ts` | Blood `http` package adapter, CORS, `$PORT` (default 4000), `$RIGVERSE_DB` (default `rigverse.db`) |
| `catalog/specs.blood` | `apps/web/src/lib/catalog.ts` (specs) | Typed compatibility specs for seeded products |
| `web/app.blood` | `apps/web/src/components/pc-forge/*` | Forge / Studio / Showcase page (HTML/CSS/JS rendered by Blood) |
| `main.blood` | — | Demo entry point running the core end to end |

Catalog seed prices (60 products, 180 price records) are curated estimates for development, not live prices.
Do not present them to users as live-checked.

### API routes

```text
GET    /                      (frontend)
GET    /health
GET    /api/v1/catalog?category=CPU&search=ryzen
POST   /api/v1/compat          (compatibility check for selected parts)
GET    /api/v1/products?category=CPU&search=ryzen&page=1&limit=24
POST   /api/v1/products
GET    /api/v1/products/{id}
PUT    /api/v1/products/{id}
DELETE /api/v1/products/{id}
GET    /api/v1/sellers
POST   /api/v1/sellers
GET    /api/v1/sellers/{id}
PUT    /api/v1/sellers/{id}
DELETE /api/v1/sellers/{id}
GET    /api/v1/prices?product_id=amd-ryzen-5-7600
GET    /api/v1/prices/latest
POST   /api/v1/prices
GET    /api/v1/prices/{id}
DELETE /api/v1/prices/{id}
GET    /api/v1/builds            (Bearer token = your builds; anonymous = public/shared)
POST   /api/v1/builds
GET    /api/v1/builds/{id}
PUT    /api/v1/builds/{id}
DELETE /api/v1/builds/{id}
GET    /api/v1/sessions
POST   /api/v1/sessions
GET    /api/v1/sessions/{id}
PUT    /api/v1/sessions/{id}
DELETE /api/v1/sessions/{id}
```

### Deliberate adaptations

- Money is whole rupees (`u64`), not float. `parse_inr` rounds paise half up.
- Time is passed in (age / now in milliseconds) instead of reading the
  clock inside, so the core is deterministic and testable.
- TypeScript arrays such as `supportedRamGen: RAMGen[]` become fixed
  fields / bitmasks, so every spec stays `Copy`.
- Compatibility score fixed: the original divided by the number of
  problems, so one warning scored 0. Here it starts at 100 and loses
  25 per error and 10 per warning.
- API field names are `snake_case`. IDs are readable slugs
  (`amd-ryzen-5-7600`, `build-1`) instead of UUIDs.
- Auth is Argon2id password hashing + opaque session tokens, with
  legacy guest Bearer labels still working for anonymous builds.
  Blood crypto is unaudited pre-alpha: prototype-grade, not
  production auth.
- Persistence is SQLite (Blood `sql` + `sql.sqlite`) instead of
  Prisma/Postgres. The API works on an in-memory store loaded from
  the database at startup; every successful mutation rewrites the
  tables in one transaction (whole-store sync, not per-row writes).
  The same query code can move to Postgres later via `sql.pg`.

## Run it

Requires Blood 0.0.28.

```sh
blood check
blood test
blood run
```

Expected demo output:

```text
RIGVERSE-Blood core
compatibility: PASS (score 100/100)
system TDP ~230W, recommended PSU 299W
CPU best price: ₹18,000 at MDComputers (LIVE)
build total: ₹59,999 (savings vs MRP ₹6,500)
```

Run the API:

```sh
blood run rigverse.app.main
# Rigverse API listening on port 4000
curl http://127.0.0.1:4000/health
curl "http://127.0.0.1:4000/api/v1/catalog?category=CPU"
# or open http://127.0.0.1:4000/ in a browser for the frontend
```

`PORT=8080 blood run rigverse.app.main` changes the port. The server
listens on `127.0.0.1` only, like Blood's `http.serve` default.

Data persists in `rigverse.db` in the working directory (created and
seeded on first boot). Set `RIGVERSE_DB=/path/to/file.db` to put it
elsewhere. Delete the file to reseed from scratch.

## Roadmap

1. **Core logic** — compatibility, pricing, totals. ✅
2. **Catalog + API** — Blood HTTP service for products, sellers, prices,
   builds, sessions. ✅
3. **Persistence** — SQLite storage replacing Prisma/Postgres. ✅
4. **Frontend** — Forge / Studio / Showcase panels served by Blood. ✅
5. **3D view** — procedural PC canvas (dependency-free JS island;
   manufacturer GLTF models / pure Blood-WASM remain future work). ✅
6. **Parity pack** — auth, presets, alerts, share links, shop pack,
   buy flow, scraper, deployment. ✅

Live prices: `python3 tools/scrape_prices.py --dry-run` (polite,
robots-aware Vedant/PrimeABGB scraper; `--apply` posts fresh prices
that flip freshness to LIVE). Deployment: see `docs/DEPLOY.md`.
