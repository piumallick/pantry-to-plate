"""Short-lived Lakebase passwords from the Databricks SDK.

Untested here: it needs a real workspace. Pattern from
https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/external-apps-connect
"""

from __future__ import annotations

from collections.abc import Callable


def lakebase_password(endpoint: str) -> Callable[[], str]:
    """`endpoint` looks like projects/<id>/branches/<id>/endpoints/<id>."""
    from databricks.sdk import WorkspaceClient  # only needed on Databricks

    workspace = WorkspaceClient()

    def password() -> str:
        return workspace.postgres.generate_database_credential(endpoint=endpoint).token

    return password
