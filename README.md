# RIGVERSE-Blood

Gaming setup web with interactive and 3D models of PC — rewritten in
[Blood](https://github.com/anomalyco/blood).

This is a new repository for the Blood rewrite of
[RIGVERSE](https://github.com/rehanpro2727-gif/RIGVERSE). The original
TypeScript repository is untouched; all rewrite work lands here.

> Blood is early pre-alpha. This rewrite is a learning / prototype track,
> not a production replacement yet.

## Status

First slice landed: the pure core logic, ported from the original
TypeScript and covered by Blood tests.

| Blood file | Ported from (original RIGVERSE) | What it does |
| --- | --- | --- |
| `core/types.blood` | `shared/src/types/*`, `apps/web/src/models/*` | Categories, sockets, RAM gens, form factors, component specs, build shape |
| `core/compat.blood` | `apps/web/src/lib/engine/check.ts` | All 10 compatibility rules, overall PASS/WARN/FAIL, score |
| `core/pricing.blood` | `apps/web/src/lib/pricing/*`, `apps/web/src/models/price.ts` | Price freshness, seller aggregation (best landed price), INR parsing, slugify, product-id resolution |
| `core/totals.blood` | `apps/web/src/lib/totals.ts` | Build totals fold, best-price line split, Indian-format INR |
| `main.blood` | — | Demo entry point running the core end to end |

### Deliberate adaptations

- Money is whole rupees (`u64`), not float. `parse_inr` rounds paise half up.
- Time is passed in (age / now in milliseconds) instead of reading the
  clock inside, so the core is deterministic and testable.
- TypeScript arrays such as `supportedRamGen: RAMGen[]` become fixed
  fields / bitmasks, so every spec stays `Copy`.
- Compatibility score fixed: the original divided by the number of
  problems, so one warning scored 0. Here it starts at 100 and loses
  25 per error and 10 per warning.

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

## Roadmap

1. **Core logic** — compatibility, pricing, totals. ✅ this slice
2. **Catalog + API** — Blood HTTP service for products, sellers, prices, builds
3. **Persistence** — replace Prisma/Postgres access from Blood
4. **Frontend** — Forge / Studio / Showcase panels served by Blood
5. **3D view** — interactive PC canvas (hardest part; likely a small
   JS/Three.js island first, pure Blood/WASM later)
