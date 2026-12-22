# Architecture

This describes the **target design**. Built so far: AMFI download, validation and load into
`raw`, and dbt models `stg_nav`, `dim_scheme` and `fct_nav_daily`. Everything else below is planned.

## Shape: a modular monolith

One Python package with clear internal boundaries, not a set of network services.

## Data flow

```
AMFI NAV file ─┐
CAS statement ─┼─▶ ingestion ─▶ data/raw/ (unchanged files)
AMC holdings  ─┘   (fetch,            │ parse + validate
                    schedule:         ▼
                    Airflow)     Postgres: raw ──dbt──▶ staging ──dbt──▶ marts
                                                                           │
                                                      analytics (pure functions: XIRR, CAGR…)
                                                                           │
                                                      services (query + calculate)
                                                                           │
                                              MCP server (read-only tools) ┼ Streamlit page
                                                                           │
                                                      Claude (explains the results)
                                                                           │
                                                      verifier (numbers match tool outputs?)
```

## Planned modules

| Package | Responsibility | Rule |
|---|---|---|
| `marketlens.ingestion` | Fetch, parse, validate, load | Rejects bad rows loudly |
| `marketlens.analytics` | Financial calculations | Pure functions: no database, no network |
| `marketlens.services` | Combine queries and calculations | The only place that logic is assembled |
| `marketlens.mcp_server` | Expose services as tools | Thin adapter, read-only |

Airflow DAGs and any user interface are also thin adapters: they call these functions and contain
no business logic.

## Tool output contract

Every tool returns `{data, source, as_of, result_id}`. Claude cites the `result_id` next to each
number, and the verifier matches numbers against the logged results.

## Data layers

- **Raw files:** exactly as downloaded, never edited, so any step can be re-run.
- **raw schema:** parsed rows plus `source` and `fetched_at`.
- **staging:** cleaned and typed.
- **marts:** tables shaped for analysis.

## Data sources

| Source | Used for | Terms / caveats |
|---|---|---|
| AMFI NAV files | Daily NAVs | Public. Cache and attribute. |
| User's CAS | Transactions | Personal data, local only. |
| AMC monthly portfolio disclosures | Holdings | Each AMC uses its own file layout. |
| Index data (TRI) | Benchmarks | NSE terms restrict automated collection and redistribution. Approach not yet decided. |

Sites whose terms prohibit scraping are not used.
