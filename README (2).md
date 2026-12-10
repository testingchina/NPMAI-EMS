# Integration test harness

These scripts were used to check the Database, Client, Server and website code on a real
Postgres and Redis **without Docker or TimescaleDB** (the few TimescaleDB functions are replaced by
do-nothing stand-ins, so real TimescaleDB behaviour is still untested).

Setup (once):

    pip install pgserver psycopg2-binary asyncpg httpx fastapi "uvicorn[standard]" gmqtt "redis>=5" \
        pydantic-settings itsdangerous flask numpy scikit-learn joblib pytest
    # Redis is only needed for check_server_ingestion.py:
    redis-server --port 6399 --daemonize yes --save ""

Run each from the repo root (each prints PASS/FAIL lines and a final ALL PASSED):

    python test/harness/check_migrations.py new       # SQL files run in order, twice (re-run safe)
    python test/harness/check_client_scripts.py       # provisioning + EMQX user scripts (mock EMQX)
    python test/harness/check_server_ingestion.py     # ingestion, shutdown drain, physics-service reclaim
    python test/harness/check_layer5_6_website.py     # LLM adapters, audit, API login tokens, website

Unit tests for the maths (no database needed):

    cd NPMAI_Server && python -m pytest ../test -q
