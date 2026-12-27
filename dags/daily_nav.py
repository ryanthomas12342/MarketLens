"""Daily NAV pipeline: download AMFI's NAV file, rebuild the dbt models, check freshness.

Airflow only schedules. Each task runs a command we already run by hand, in MarketLens's own
virtualenv; no business logic lives in this file. If a task fails for good, the tasks after
it are marked upstream_failed and do not run, so the marts are never rebuilt on a failed load.
"""

from datetime import timedelta

import pendulum
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

PROJECT = "/opt/marketlens"  # where compose.yaml mounts src/, dbt/, config/ and data/
PYTHON = "/opt/marketlens-venv/bin/python"
DBT = "/opt/marketlens-venv/bin/dbt"

# Added to the container's environment (which already holds the database settings).
MARKETLENS_ENV = {
    "PYTHONPATH": f"{PROJECT}/src",
    "DBT_PROJECT_DIR": f"{PROJECT}/dbt",
    "DBT_PROFILES_DIR": f"{PROJECT}/dbt",
    "PYTHONUTF8": "1",
}


def marketlens_command(task_id: str, command: str, retries: int) -> BashOperator:
    """A task that runs one MarketLens command from the project folder."""
    return BashOperator(
        task_id=task_id,
        bash_command=command,
        cwd=PROJECT,  # data/raw/... paths are relative to the project folder
        env=MARKETLENS_ENV,
        append_env=True,  # keep the container's variables, add ours
        retries=retries,
        retry_delay=timedelta(minutes=10),
    )


with DAG(
    dag_id="daily_nav",
    description="Download AMFI's daily NAV file, load it, rebuild dbt models, check freshness",
    # 23:30 India time: the history API's upload times we saw were 22:30-22:50 IST.
    schedule="30 23 * * *",
    start_date=pendulum.datetime(2026, 12, 1, tz="Asia/Kolkata"),
    catchup=False,  # a missed day is not replayed: the file only ever holds the latest NAVs
    max_active_runs=1,  # two runs never load at the same time
    tags=["marketlens", "nav"],
    doc_md=__doc__,
):
    # Network calls fail for passing reasons, so retry them.
    download_and_load = marketlens_command(
        "download_and_load", f"{PYTHON} -m marketlens.ingestion.load", retries=3
    )
    # A failing dbt test fails the same way on a retry; one retry covers a brief outage only.
    dbt_build = marketlens_command("dbt_build", f"{DBT} build", retries=1)
    freshness_check = marketlens_command("freshness_check", f"{DBT} source freshness", retries=1)

    download_and_load >> dbt_build >> freshness_check
