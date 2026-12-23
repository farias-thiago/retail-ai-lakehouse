"""Deploy the Fabric items in fabric/workspace with fabric-cicd.

Environment-specific values never live in Git. Items reference placeholders, replaced in a temporary copy:
    {{WORKSPACE_ID}}, {{SNOWFLAKE_CONNECTION_ID}}   from fabric/environment.json (written by fabric/bootstrap.py)
    {{MIRROR_ID}}, {{LAKEHOUSE_ID}}, ...             from the workspace itself, after the stage that creates them
    {{FORECAST_MODULE}}                              src/retail_lakehouse/forecast.py, inlined into the notebook
Stages run in order because later items point at earlier ones (shortcuts at the mirror, the notebook at the
lakehouse, the semantic model at the lakehouse SQL endpoint).
Authentication: Azure CLI with the personal config directory (see retail_lakehouse.fabric_api).

    python fabric/deploy.py [--stages mirror lakehouse compute bi]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

from retail_lakehouse.fabric_api import AZURE_CONFIG_DIR, call, find
from retail_lakehouse.settings import require

HERE = Path(__file__).parent
ROOT = HERE.parent
STAGES = {
    "mirror": ["MirroredDatabase"],
    "lakehouse": ["Lakehouse"],
    "compute": ["Notebook", "DataPipeline"],
    # The report points at the model by relative path, which fabric-cicd resolves only when both publish together.
    "bi": ["SemanticModel", "Report"],
}
TEXT_SUFFIXES = {".json", ".py", ".tmdl", ".pbir", ".pbism", ".platform", ".ipynb"}


def placeholder_values(ws: str, env: dict) -> dict[str, str]:
    values = {"WORKSPACE_ID": ws, "SNOWFLAKE_CONNECTION_ID": env["connection_id"]}
    items = call("GET", f"/workspaces/{ws}/items")["value"]
    for key, (kind, name) in {
        "MIRROR_ID": ("MirroredDatabase", "retail_snowflake"),
        "LAKEHOUSE_ID": ("Lakehouse", "lh_retail"),
        "NOTEBOOK_ID": ("Notebook", "nb_demand_forecast"),
        "SEMANTIC_MODEL_ID": ("SemanticModel", "Retail Lakehouse"),
    }.items():
        item = next((i for i in items if i["type"] == kind and i["displayName"] == name), None)
        if item:
            values[key] = item["id"]
    if "LAKEHOUSE_ID" in values:
        lh = call("GET", f"/workspaces/{ws}/lakehouses/{values['LAKEHOUSE_ID']}")["properties"]
        sql = lh.get("sqlEndpointProperties") or {}
        if sql.get("id"):
            values["LAKEHOUSE_SQL_ENDPOINT_ID"] = sql["id"]
            values["LAKEHOUSE_SQL_ENDPOINT"] = sql["connectionString"]
    return values


def render(values: dict[str, str], target: Path) -> None:
    shutil.copytree(HERE / "workspace", target, dirs_exist_ok=True)
    module = (ROOT / "src/retail_lakehouse/forecast.py").read_text()
    for f in target.rglob("*"):
        if not f.is_file() or (f.suffix not in TEXT_SUFFIXES and f.name != ".platform"):
            continue
        text = f.read_text()
        if f.suffix == ".ipynb":
            nb = json.loads(text)
            for cell in nb["cells"]:
                if "".join(cell["source"]).strip() == "# {{FORECAST_MODULE}}":
                    cell["source"] = module.splitlines(keepends=True)
            text = json.dumps(nb, indent=1)
        for k, v in values.items():
            text = text.replace("{{" + k + "}}", v)
        f.write_text(text)


def start_mirror(ws: str) -> None:
    db = find(call("GET", f"/workspaces/{ws}/mirroredDatabases")["value"], "retail_snowflake")
    path = f"/workspaces/{ws}/mirroredDatabases/{db['id']}"
    if call("POST", f"{path}/getMirroringStatus").get("status") in ("Running", "Initializing", "Starting"):
        return
    call("POST", f"{path}/startMirroring")
    for _ in range(60):
        time.sleep(10)
        if call("POST", f"{path}/getMirroringStatus").get("status") == "Running":
            return


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--stages", nargs="*", default=list(STAGES))
    args = p.parse_args()
    os.environ["AZURE_CONFIG_DIR"] = AZURE_CONFIG_DIR
    from azure.identity import AzureCliCredential  # noqa: PLC0415 (after AZURE_CONFIG_DIR is set)
    from fabric_cicd import FabricWorkspace, append_feature_flag, publish_all_items  # noqa: PLC0415

    append_feature_flag("enable_shortcut_publish")  # shortcuts.metadata.json is skipped without it

    env = json.loads((HERE / "environment.json").read_text())
    ws = env["workspace_id"]
    credential = AzureCliCredential(tenant_id=require("FABRIC_TENANT"))
    for stage in args.stages:
        values = placeholder_values(ws, env)
        with tempfile.TemporaryDirectory() as raw_tmp:
            # Resolved: fabric-cicd resolves the report's byPath and compares it with the item paths it holds
            # (on macOS /var is a link to /private/var).
            tmp = str(Path(raw_tmp).resolve())
            render(values, Path(tmp))
            workspace = FabricWorkspace(
                workspace_id=ws,
                repository_directory=tmp,
                item_type_in_scope=STAGES[stage],
                token_credential=credential,
            )
            publish_all_items(workspace)
        if stage == "mirror":
            start_mirror(ws)
        print(f"== stage {stage} deployed")


if __name__ == "__main__":
    main()
