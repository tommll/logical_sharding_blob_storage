# Storage Operation Benchmark

How many operations reach the storage accounts when HEAD and LIST go straight to storage (**before**), versus when the gateway answers them from its metadata store (**after**). Both phases replay the identical request plan against the identical dataset.

Storage ops per request for LIST is *shards × pages*: with no metadata layer every shard has to be enumerated, and each page of results is its own billable request, so the figure grows with how many objects the shards hold — orphaned blobs from overwrites included.

## Summary

| Scenario | Client requests | Storage ops before | Storage ops after | Change |
|---|---:|---:|---:|---:|
| Quick Check (`quick`) | 200 | 547 | 105 | -80.8% |
| Realistic Mixed Workload (`realistic-mix`) | 2000 | 4728 | 1215 | -74.3% |
| Metadata-Intensive (`metadata-heavy`) | 2000 | 6665 | 563 | -91.6% |
| Read-Heavy Workload (`read-heavy`) | 2000 | 3132 | 1622 | -48.2% |
| HEAD Only (`head-only`) | 1000 | 2182 | 0 | -100.0% |
| LIST Only (`list-only`) | 150 | 1350 | 0 | -100.0% |

## Quick Check (`quick`)

Small run to validate the harness end to end

- Client requests: **200** (GET 30%, PUT 20%, LIST 30%, HEAD 20%)
- Seeded objects: 100 in 3 buckets, 5 concurrent clients

| Operation | Client requests | Before | After | Delta | Change | Storage ops per request |
|---|---:|---:|---:|---:|---:|---:|
| PUT | 41 | 41 | 41 | +0 | +0.0% | 1.00 → 1.00 |
| GET | 64 | 64 | 64 | +0 | +0.0% | 1.00 → 1.00 |
| HEAD | 32 | 64 | 0 | -64 | -100.0% | 2.00 → 0.00 |
| LIST | 63 | 378 | 0 | -378 | -100.0% | 6.00 → 0.00 |
| **Total** | **200** | **547** | **105** | **-442** | **-80.8%** | **2.73 → 0.53** |

Client-observed latency (ms):

| Operation | Before p50 | Before p95 | After p50 | After p95 |
|---|---:|---:|---:|---:|
| PUT | 568.2 | 1840.4 | 72.3 | 89.3 |
| GET | 307.1 | 1442.0 | 30.4 | 54.3 |
| HEAD | 13.7 | 529.2 | 8.3 | 25.2 |
| LIST | 536.5 | 1009.9 | 16.4 | 34.8 |

Projected request cost at 1000 client req/s: **$32,547/month → $3,498/month** (saves $29,048, 89.3%).

## Realistic Mixed Workload (`realistic-mix`)

Production-like mix: 40% of traffic is HEAD or LIST

- Client requests: **2000** (GET 40%, PUT 20%, LIST 25%, HEAD 15%)
- Seeded objects: 1000 in 5 buckets, 10 concurrent clients

| Operation | Client requests | Before | After | Delta | Change | Storage ops per request |
|---|---:|---:|---:|---:|---:|---:|
| PUT | 402 | 402 | 402 | +0 | +0.0% | 1.00 → 1.00 |
| GET | 832 | 812 | 813 | +1 | +0.1% | 0.98 → 0.98 |
| HEAD | 270 | 538 | 0 | -538 | -100.0% | 1.99 → 0.00 |
| LIST | 496 | 2976 | 0 | -2976 | -100.0% | 6.00 → 0.00 |
| **Total** | **2000** | **4728** | **1215** | **-3513** | **-74.3%** | **2.36 → 0.61** |

Client-observed latency (ms):

| Operation | Before p50 | Before p95 | After p50 | After p95 |
|---|---:|---:|---:|---:|
| PUT | 1893.5 | 4202.4 | 190.8 | 284.7 |
| GET | 623.3 | 2005.8 | 67.3 | 139.3 |
| HEAD | 38.3 | 733.5 | 19.3 | 48.9 |
| LIST | 689.6 | 1556.0 | 44.2 | 88.8 |

Projected request cost at 1000 client req/s: **$26,433/month → $3,543/month** (saves $22,890, 86.6%).

## Metadata-Intensive (`metadata-heavy`)

HEAD/LIST dominated workload — the best case for the layer

- Client requests: **2000** (GET 20%, PUT 10%, LIST 40%, HEAD 30%)
- Seeded objects: 1000 in 5 buckets, 10 concurrent clients

| Operation | Client requests | Before | After | Delta | Change | Storage ops per request |
|---|---:|---:|---:|---:|---:|---:|
| PUT | 205 | 205 | 205 | +0 | +0.0% | 1.00 → 1.00 |
| GET | 411 | 352 | 358 | +6 | +1.7% | 0.86 → 0.87 |
| HEAD | 572 | 1236 | 0 | -1236 | -100.0% | 2.16 → 0.00 |
| LIST | 812 | 4872 | 0 | -4872 | -100.0% | 6.00 → 0.00 |
| **Total** | **2000** | **6665** | **563** | **-6102** | **-91.6%** | **3.33 → 0.28** |

Client-observed latency (ms):

| Operation | Before p50 | Before p95 | After p50 | After p95 |
|---|---:|---:|---:|---:|
| PUT | 5707.7 | 8824.4 | 318.0 | 524.5 |
| GET | 1724.6 | 3867.1 | 103.2 | 206.2 |
| HEAD | 482.9 | 1703.3 | 31.2 | 92.5 |
| LIST | 1338.5 | 2520.6 | 64.4 | 119.2 |

Projected request cost at 1000 client req/s: **$39,459/month → $1,772/month** (saves $37,687, 95.5%).

## Read-Heavy Workload (`read-heavy`)

Mostly object reads, which both designs must send to storage

- Client requests: **2000** (GET 70%, PUT 10%, LIST 10%, HEAD 10%)
- Seeded objects: 1000 in 5 buckets, 10 concurrent clients

| Operation | Client requests | Before | After | Delta | Change | Storage ops per request |
|---|---:|---:|---:|---:|---:|---:|
| PUT | 194 | 194 | 194 | +0 | +0.0% | 1.00 → 1.00 |
| GET | 1428 | 1428 | 1428 | +0 | +0.0% | 1.00 → 1.00 |
| HEAD | 188 | 370 | 0 | -370 | -100.0% | 1.97 → 0.00 |
| LIST | 190 | 1140 | 0 | -1140 | -100.0% | 6.00 → 0.00 |
| **Total** | **2000** | **3132** | **1622** | **-1510** | **-48.2%** | **1.57 → 0.81** |

Client-observed latency (ms):

| Operation | Before p50 | Before p95 | After p50 | After p95 |
|---|---:|---:|---:|---:|
| PUT | 1224.4 | 4794.1 | 370.6 | 708.6 |
| GET | 492.2 | 2305.0 | 157.8 | 423.8 |
| HEAD | 29.3 | 881.9 | 65.3 | 168.6 |
| LIST | 897.3 | 2908.5 | 140.0 | 365.6 |

Projected request cost at 1000 client req/s: **$11,209/month → $2,341/month** (saves $8,868, 79.1%).

## HEAD Only (`head-only`)

Isolates the per-HEAD shard fan-out cost

- Client requests: **1000** (HEAD 100%)
- Seeded objects: 500 in 3 buckets, 10 concurrent clients

| Operation | Client requests | Before | After | Delta | Change | Storage ops per request |
|---|---:|---:|---:|---:|---:|---:|
| HEAD | 1000 | 2182 | 0 | -2182 | -100.0% | 2.18 → 0.00 |
| **Total** | **1000** | **2182** | **0** | **-2182** | **-100.0%** | **2.18 → 0.00** |

Client-observed latency (ms):

| Operation | Before p50 | Before p95 | After p50 | After p95 |
|---|---:|---:|---:|---:|
| HEAD | 48.9 | 111.1 | 13.9 | 64.9 |

Projected request cost at 1000 client req/s: **$2,658/month → $0/month** (saves $2,658, 100.0%).

## LIST Only (`list-only`)

Isolates the per-LIST cost, with enough objects to paginate

- Client requests: **150** (LIST 100%)
- Seeded objects: 3500 in 3 buckets, 10 concurrent clients

| Operation | Client requests | Before | After | Delta | Change | Storage ops per request |
|---|---:|---:|---:|---:|---:|---:|
| LIST | 150 | 1350 | 0 | -1350 | -100.0% | 9.00 → 0.00 |
| **Total** | **150** | **1350** | **0** | **-1350** | **-100.0%** | **9.00 → 0.00** |

Client-observed latency (ms):

| Operation | Before p50 | Before p95 | After p50 | After p95 |
|---|---:|---:|---:|---:|
| LIST | 10953.3 | 18597.4 | 488.8 | 704.3 |

Projected request cost at 1000 client req/s: **$136,469/month → $0/month** (saves $136,469, 100.0%).
