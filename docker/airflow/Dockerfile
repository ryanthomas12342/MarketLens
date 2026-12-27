# Airflow image with MarketLens's own Python environment beside it.
#
# Airflow and MarketLens each get their own virtualenv: Airflow pins hundreds of package
# versions, and ours (SQLAlchemy, dbt) must not have to agree with them. Tasks call our
# environment by its full path, /opt/marketlens-venv/bin/python.
#
# Only dependencies are baked in. Our code (src/, dbt/, dags/) is mounted at run time, so
# editing it needs no rebuild; changing pyproject.toml or uv.lock does.
FROM apache/airflow:3.4.1

USER root
COPY --from=ghcr.io/astral-sh/uv:0.11.16 /uv /usr/local/bin/uv

ENV UV_PYTHON_INSTALL_DIR=/opt/uv-python \
    UV_PROJECT_ENVIRONMENT=/opt/marketlens-venv \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1

WORKDIR /opt/marketlens-build
COPY pyproject.toml uv.lock README.md ./
# --frozen: install exactly what uv.lock says, never re-resolve.
# --no-install-project: the package itself comes from the mounted src/ via PYTHONPATH.
# --no-default-groups --group dbt: runtime packages plus dbt, no dev tools.
RUN uv sync --frozen --no-install-project --no-default-groups --group dbt --python 3.12 \
    && rm -rf /root/.cache/uv

USER airflow
WORKDIR /opt/airflow
