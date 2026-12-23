"""Create (or find) the Fabric workspace and the Snowflake connection the mirrored database uses.

These two hold environment-specific facts (capacity, credentials), so they are created here through the REST API;
the items inside the workspace are deployed from Git by fabric/deploy.py with fabric-cicd.
The connection authenticates as FABRIC_MIRROR_SVC with its private key, read from a local file and never stored.

    python fabric/bootstrap.py
"""

from __future__ import annotations

import json
from pathlib import Path

from retail_lakehouse.fabric_api import call, find
from retail_lakehouse.settings import require

WORKSPACE = "Retail AI Lakehouse"
CONNECTION = "snowflake-retail-fabric-mirror"
PRIVATE_KEY = Path.home() / ".snowflake-personal/keys/fabric_mirror_rsa_key.p8"
STATE = Path(__file__).with_name("environment.json")


def main() -> None:
    snowflake_server = f"{require('RETAIL_SF_ACCOUNT').lower()}.snowflakecomputing.com"
    capacity = next(
        c for c in call("GET", "/capacities")["value"] if c["sku"].startswith("FT") and c["state"] == "Active"
    )
    ws = find(call("GET", "/workspaces")["value"], WORKSPACE)
    if not ws:
        ws = call(
            "POST",
            "/workspaces",
            {
                "displayName": WORKSPACE,
                "capacityId": capacity["id"],
                "description": "Retail AI lakehouse: Snowflake mirror, forecast, Direct Lake report",
            },
        )
    print(f"workspace {ws['id']} on capacity {capacity['displayName']} ({capacity['sku']}, {capacity['region']})")

    conn = find(call("GET", "/connections")["value"], CONNECTION)
    if not conn:
        conn = call(
            "POST",
            "/connections",
            {
                "connectivityType": "ShareableCloud",
                "displayName": CONNECTION,
                "connectionDetails": {
                    "type": "Snowflake",
                    "creationMethod": "Snowflake.Databases",
                    "parameters": [
                        {"dataType": "Text", "name": "server", "value": snowflake_server},
                        {"dataType": "Text", "name": "warehouse", "value": "RETAIL_WH"},
                        {"dataType": "Text", "name": "Role", "value": "RETAIL_FABRIC_MIRROR"},
                    ],
                },
                "privacyLevel": "Organizational",
                "credentialDetails": {
                    "singleSignOnType": "None",
                    "connectionEncryption": "NotEncrypted",
                    "skipTestConnection": False,
                    "credentials": {
                        "credentialType": "KeyPair",
                        "identifier": "FABRIC_MIRROR_SVC",
                        "privateKey": PRIVATE_KEY.read_text(),
                        "passphrase": "",
                    },
                },
            },
        )
    print(f"connection {conn['id']} ({CONNECTION})")
    STATE.write_text(json.dumps({"workspace_id": ws["id"], "connection_id": conn["id"]}, indent=2) + "\n")


if __name__ == "__main__":
    main()
