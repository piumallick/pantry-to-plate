"""Create the tables. Run once per deployment, with PANTRY_DB_CONNINFO set.

python -m pantry_agent.adapters.databricks.setup_database
"""

import os

from pantry_agent.adapters.databricks import lakebase


def main() -> None:
    password = None
    if endpoint := os.environ.get("PANTRY_LAKEBASE_ENDPOINT"):
        from pantry_agent.adapters.databricks.credentials import lakebase_password

        password = lakebase_password(endpoint)
    with lakebase.make_pool(os.environ["PANTRY_DB_CONNINFO"], password) as pool:
        lakebase.setup(pool)
    print("Tables are ready.")


if __name__ == "__main__":
    main()
