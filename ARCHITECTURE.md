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
- **raw schema:** parsed rows plus `source` and `fetched_at`; daily file in `raw.nav`, history in
  `raw.nav_history`.
- **staging:** cleaned and typed.
- **marts:** tables shaped for analysis.

## Data sources

| Source | Used for | Terms / caveats |
|---|---|---|
| AMFI NAV files | Daily NAVs | Public. Cache and attribute. |
| AMFI NAV history API | History for the watchlist | Undocumented; personal use; watchlist only (DECISIONS 014). |
| User's CAS | Transactions | Personal data, local only. |
| AMC monthly portfolio disclosures | Holdings | Each AMC uses its own file layout. |
| Index data (TRI) | Benchmarks | NSE terms restrict automated collection and redistribution. Approach not yet decided. |

Sites whose terms prohibit scraping are not used.

## Running services

```
docker compose (project "marketlens")
  postgres            databases "marketlens" (raw, staging, marts) and "airflow" (Airflow metadata)
  airflow-apiserver   UI and API on 127.0.0.1:8081     ┐ profile "airflow",
  airflow-scheduler   decides and runs tasks (Local)   │ image = Airflow 3.4.1 +
  airflow-dag-processor  parses dags/                  ┘ /opt/marketlens-venv

daily_nav (23:30 IST):  download_and_load ──▶ dbt_build ──▶ freshness_check
                        python -m marketlens   dbt build     dbt source freshness
                        .ingestion.load
```
