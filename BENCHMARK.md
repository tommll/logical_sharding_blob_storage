# Storage Operation Benchmark

The claim behind this system is that answering HEAD and LIST from metadata
keeps those requests off the storage accounts. This benchmark measures it:
it runs the same workload twice and counts every request that actually
reached a shard.

```
before   HEAD and LIST go straight to storage, the way a client talked to
         Azure before this layer existed
after    HEAD and LIST are answered by the gateway from PostgreSQL/Redis
```

GET, PUT and DELETE behave identically in both phases — they have to move
bytes — so any difference in the totals comes from HEAD and LIST alone.

## Running it

```bash
make up                    # bring up postgres, redis, 3 MinIO shards, gateway
make benchmark             # production-like mix
make benchmark-all         # every scenario, writes JSON + Markdown reports
```

Or directly, for more control:

```bash
python -m simulations.benchmark --list-scenarios
python -m simulations.benchmark --scenario metadata-heavy --purge
python -m simulations.benchmark --scenario realistic-mix \
    --requests 5000 --seed-objects 2000 --workers 20 \
    --output results.json --markdown results.md
```

Useful flags:

| Flag | Meaning |
|---|---|
| `--scenario` / `--all` | One scenario, or every scenario in sequence |
| `--purge` | Delete benchmark buckets before seeding, so runs are repeatable |
| `--requests`, `--seed-objects`, `--workers` | Override the scenario's size |
| `--seed` | RNG seed for the request plan (default 42) |
| `--projected-rps` | Traffic level to project the monthly cost at |
| `--output`, `--markdown` | Write the results as JSON / Markdown |

## Scenarios

| Scenario | Mix | What it shows |
|---|---|---|
| `quick` | GET 30 / PUT 20 / LIST 30 / HEAD 20 | Fast check that the harness works |
| `realistic-mix` | GET 40 / PUT 20 / LIST 25 / HEAD 15 | Production-like traffic, hot keys |
| `metadata-heavy` | GET 20 / PUT 10 / LIST 40 / HEAD 30 | Best case for the metadata layer |
| `read-heavy` | GET 70 / PUT 10 / LIST 10 / HEAD 10 | Worst case — most traffic must reach storage anyway |
| `head-only` | HEAD 100 | Isolates the per-HEAD shard fan-out |
| `list-only` | LIST 100 | Isolates the per-LIST enumeration, with enough objects to paginate |

`realistic-mix` and `metadata-heavy` seed fewer objects than they have keys, so
a share of the HEADs miss. A miss is the worst case for the old design: every
shard gets probed and none of them answers.

## How the measurement works

Each shard's blob client is wrapped in `CountingBlobClient`
(`src/clients/counting_client.py`), which increments a counter for every
request it forwards to storage. The gateway exposes the tally:

```bash
curl localhost:8000/api/backend-ops        # totals by op, by shard, by caller
curl -X POST localhost:8000/api/backend-ops/reset
```

The benchmark resets the counters, replays the request plan, and reads them
back. Nothing is modelled or extrapolated except the monthly cost projection.

### What "before" actually does

A request carrying `X-Bench-Mode: direct` makes the gateway skip the metadata
layer for HEAD and LIST and issue the storage requests the pre-metadata design
needed:

- **HEAD** — with no metadata there is nothing that says which shard holds a
  key, so the shards are probed in random order until one answers. A hit costs
  on average half the shards, a miss costs all of them. With three shards that
  is ~2.2 storage requests per HEAD.
- **LIST** — a bucket's objects are spread over every shard, so the listing
  enumerates all of them and merges the results. Storage returns keys a page at
  a time (1000 for S3/MinIO, 5000 for Azure) and each page is its own billable
  request.

Two details are worth being explicit about, because they are the places where
the harness leans on metadata that the "before" design would not have had:

1. Physical blobs are named `blobs/{uuid}`, so the gateway looks up the
   physical name (HEAD) and translates names back to logical keys (LIST) via
   the metadata store. A pre-sharding layout got both for free from the object
   name itself. Those lookups are not counted as storage requests, because in
   the old design they were not storage requests.
2. All buckets share one physical container per shard, so a direct LIST pages
   through everything the shard holds, not just the target bucket. That is the
   real cost of this physical layout; a container-per-bucket layout would scale
   with the bucket instead. The report prints how many objects the system holds
   so the LIST number stays interpretable.

Because of (2), objects left over from earlier runs inflate the LIST figures —
including orphaned physical blobs from overwrites, which the cleanup worker
only removes after its retention window. Use `--purge`, or `make clean && make
up` for a completely fresh set of shards, when comparing runs.

## Reading the report

```
Operation Client reqs    Before     After     Delta    Change         Ops/req
HEAD              270       524         0      -524   -100.0%    1.94 → 0.00
LIST              496      1488         0     -1488   -100.0%    3.00 → 0.00
```

- **Client reqs** — requests the gateway served
- **Before / After** — requests that reached storage in each phase
- **Ops/req** — storage requests each client request cost. This is the number
  that matters for capacity: a HEAD that probes three shards spends three times
  the account QPS budget of a single request.

GET and PUT should read the same in both phases — they are the control. Small
differences (a percent or two on GET) come from writes in the plan: a key the
first phase created is found by a GET in the second, and a GET that misses
costs no storage request at all.

The per-shard table shows the same totals split by storage account, which is
what a per-account QPS limit is actually measured against. The latency table is
secondary — the shard clients are synchronous, so the "before" numbers include
queueing inside the gateway and should be read as a lower bound on the gap, not
as a precise latency measurement.

The cost projection converts the measured mix to Azure Blob list prices (hot,
LRS): $0.0585 per 10k for LIST and PUT, $0.0047 per 10k for GET and HEAD, and
scales it to the traffic level given by `--projected-rps`. LIST sits in the
expensive tier, which is why removing LIST traffic dominates the saving.
