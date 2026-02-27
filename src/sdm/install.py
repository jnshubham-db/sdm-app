"""CLI installer for deploying SDM to a Databricks workspace.

Provides the ``sdm`` CLI entry-point with two commands:

* ``sdm install`` -- interactive guided deployment of the notebook, job,
  Databricks App, and config table.
* ``sdm run`` -- thin wrapper around the local CLI data-movement executor.
"""

from __future__ import annotations

import base64
import importlib.resources
import io
import os
from pathlib import Path, PurePosixPath
from typing import Optional

import click

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_APP_YAML_TEMPLATE = """\
command:
  - uvicorn
  - src.app.main:app
  - --host
  - 0.0.0.0
  - --port
  - 8000

env:
  - name: DATABRICKS_WAREHOUSE_ID
    value: "{warehouse_id}"
  - name: DATABRICKS_WORKFLOW_ID
    value: "{workflow_id}"
  - name: DATABRICKS_CATALOG
    value: "{catalog}"
  - name: DATABRICKS_SCHEMA
    value: "{schema}"
  - name: DATABRICKS_CONFIG_TABLE
    value: "{config_table}"
  - name: DSPY_MODEL_NAME
    value: "{model_name}"
"""

_REQUIREMENTS_TXT = """\
databricks-sdk>=0.67.0
dspy-ai>=3.0.3
fastapi>=0.118.3
pydantic>=2.12.0
python-dotenv>=1.1.1
uvicorn>=0.37.0
"""

_CONFIG_TABLE_DDL = """\
CREATE TABLE IF NOT EXISTS {full_table_name} (
    id BIGINT GENERATED ALWAYS AS IDENTITY,
    source_table STRING NOT NULL,
    target_table STRING NOT NULL,
    target_view STRING,
    filter_column STRING,
    lookback_days INT,
    use_limit BOOLEAN,
    limit_rows INT,
    use_custom_filter BOOLEAN,
    custom_filter STRING,
    mask_columns STRING,
    mask_algorithm STRING NOT NULL,
    table_ddl STRING,
    view_ddl STRING,
    is_active BOOLEAN NOT NULL,
    created_at TIMESTAMP,
    updated_at TIMESTAMP
)
USING DELTA
"""

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _step(msg: str) -> None:
    """Print a highlighted step message."""
    click.echo(click.style(f"\n>> {msg}", fg="cyan", bold=True))


def _ok(msg: str) -> None:
    """Print a success message."""
    click.echo(click.style(f"   {msg}", fg="green"))


def _info(msg: str) -> None:
    """Print an informational message."""
    click.echo(click.style(f"   {msg}", fg="white"))


def _err(msg: str) -> None:
    """Print an error message."""
    click.echo(click.style(f"   {msg}", fg="red", bold=True))


def _read_package_file(package: str, filename: str) -> bytes:
    """Read a file bundled inside the installed package.

    Args:
        package: Dotted package path (e.g. ``src.sdm.notebooks``).
        filename: File name inside that package.

    Returns:
        Raw bytes of the file.
    """
    ref = importlib.resources.files(package).joinpath(filename)
    return ref.read_bytes()


def _collect_source_files(base_path: Path) -> list[tuple[Path, str]]:
    """Walk *base_path* and return ``(absolute_path, relative_posix_path)`` pairs.

    Only includes ``.py``, ``.html``, ``.js``, and ``.yaml`` files.

    Args:
        base_path: Root directory to walk.

    Returns:
        List of (local_path, relative_posix_path) tuples.
    """
    allowed_extensions = {".py", ".html", ".js", ".yaml", ".txt"}
    pairs: list[tuple[Path, str]] = []
    for root, _dirs, files in os.walk(base_path):
        for fname in files:
            fpath = Path(root) / fname
            if fpath.suffix in allowed_extensions:
                rel = fpath.relative_to(base_path)
                pairs.append((fpath, str(PurePosixPath(rel))))
    return pairs


def _get_src_root() -> Path:
    """Return the filesystem path of the installed ``src`` package.

    This works whether the code is run from a wheel install or from the
    source tree directly.

    Returns:
        Path to the ``src/`` directory.
    """
    return Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


@click.group()
def cli() -> None:
    """Secure Data Movement -- deploy and run."""


@cli.command()
@click.option(
    "--profile",
    default="DEFAULT",
    prompt="Databricks CLI profile",
    help="Databricks CLI profile name.",
)
@click.option(
    "--app-name",
    default="sdm-app",
    prompt="Databricks App name",
    help="Name for the Databricks App.",
)
@click.option(
    "--workflow-name",
    default="sdm-workflow",
    prompt="Workflow / Job name",
    help="Name for the Databricks Job.",
)
@click.option(
    "--warehouse-id",
    prompt="SQL Warehouse ID",
    help="Databricks SQL Warehouse ID.",
)
@click.option(
    "--catalog",
    default="testc1",
    prompt="Unity Catalog name",
    help="Default catalog.",
)
@click.option(
    "--schema",
    default="demo",
    prompt="Schema name",
    help="Default schema.",
)
@click.option(
    "--config-table",
    default="sdm_config",
    prompt="Config table name",
    help="Delta table that stores SDM configurations.",
)
@click.option(
    "--model-name",
    default="databricks/databricks-claude-sonnet-4",
    prompt="DSPy model name",
    help="Foundation model for PII detection.",
)
@click.option(
    "--workspace-path",
    default="/Workspace/apps/sdm",
    prompt="Workspace path for notebooks and app code",
    help="Root workspace path where notebooks and app source are uploaded.",
)
def install(
    profile: str,
    app_name: str,
    workflow_name: str,
    warehouse_id: str,
    catalog: str,
    schema: str,
    config_table: str,
    model_name: str,
    workspace_path: str,
) -> None:
    """Deploy SDM to a Databricks workspace.

    Uploads the execution notebook, creates a workflow job, deploys the
    web application as a Databricks App, and initialises the config table.
    """
    # Late imports so the CLI loads fast and SDK is only needed here.
    from databricks.sdk import WorkspaceClient
    from databricks.sdk.service import apps, jobs
    from databricks.sdk.service.sql import StatementState
    from databricks.sdk.service.workspace import ImportFormat, Language

    click.echo(click.style("\n=== Secure Data Movement -- Installer ===\n", fg="cyan", bold=True))

    # ---- 1. Connect -------------------------------------------------------
    _step("Connecting to Databricks ...")
    try:
        w = WorkspaceClient(profile=profile)
        me = w.current_user.me()
        username = me.user_name
        _ok(f"Authenticated as {username}")
    except Exception as exc:
        _err(f"Failed to connect: {exc}")
        raise SystemExit(1) from exc

    # ---- 2. Upload notebook ------------------------------------------------
    _step("Uploading execution notebook ...")
    ws_root = workspace_path.rstrip("/")
    notebook_dir = f"{ws_root}/notebooks"
    notebook_workspace_path = f"{notebook_dir}/execute_ddl_parallel"

    try:
        notebook_bytes = _read_package_file(
            "src.sdm.notebooks", "execute_ddl_parallel.py"
        )
        w.workspace.mkdirs(notebook_dir)
        try:
            w.workspace.delete(notebook_workspace_path)
        except Exception:
            pass
        w.workspace.import_(
            content=base64.b64encode(notebook_bytes).decode(),
            path=notebook_workspace_path,
            format=ImportFormat.SOURCE,
            language=Language.PYTHON,
            overwrite=True,
        )
        _ok(f"Notebook uploaded to {notebook_workspace_path}")
    except Exception as exc:
        _err(f"Notebook upload failed: {exc}")
        raise SystemExit(1) from exc

    # ---- 3. Create Job / Workflow (or reuse existing) -----------------------
    _step("Creating Databricks Job ...")
    full_config_table = f"{catalog}.{schema}.{config_table}"
    job_id: str | None = None

    try:
        for j in w.jobs.list(name=workflow_name):
            job_id = str(j.job_id)
            _ok(f"Job already exists  --  ID: {job_id}  Name: {workflow_name}")
            break

        if job_id is None:
            created_job = w.jobs.create(
                name=workflow_name,
                parameters=[
                    jobs.JobParameterDefinition(
                        name="config_table", default=full_config_table
                    ),
                    jobs.JobParameterDefinition(
                        name="execution_type", default="table"
                    ),
                ],
                tasks=[
                    jobs.Task(
                        task_key="execute_ddl",
                        description="Run parallel DDL execution for active SDM configs",
                        notebook_task=jobs.NotebookTask(
                            notebook_path=notebook_workspace_path,
                        ),
                    )
                ],
            )
            job_id = str(created_job.job_id)
            _ok(f"Job created  --  ID: {job_id}  Name: {workflow_name}")
    except Exception as exc:
        _err(f"Job creation failed: {exc}")
        raise SystemExit(1) from exc

    # ---- 4. Upload app source files ----------------------------------------
    _step("Uploading app source files ...")
    app_workspace_dir = f"{ws_root}/app"
    src_root = _get_src_root()

    try:
        source_files = _collect_source_files(src_root)
        created_dirs: set[str] = set()
        uploaded = 0
        for local_path, rel_posix in source_files:
            target_path = f"{app_workspace_dir}/src/{rel_posix}"
            parent_dir = str(PurePosixPath(target_path).parent)
            if parent_dir not in created_dirs:
                w.workspace.mkdirs(parent_dir)
                created_dirs.add(parent_dir)
            with open(local_path, "rb") as fh:
                w.workspace.upload(
                    target_path,
                    fh,
                    format=ImportFormat.AUTO,
                    overwrite=True,
                )
            uploaded += 1

        _ok(f"Uploaded {uploaded} files to {app_workspace_dir}/src/")
    except Exception as exc:
        _err(f"Source upload failed: {exc}")
        raise SystemExit(1) from exc

    # ---- 5. Generate and upload app.yaml -----------------------------------
    _step("Generating app.yaml ...")
    app_yaml_content = _APP_YAML_TEMPLATE.format(
        warehouse_id=warehouse_id,
        workflow_id=job_id,
        catalog=catalog,
        schema=schema,
        config_table=config_table,
        model_name=model_name,
    )

    try:
        w.workspace.upload(
            f"{app_workspace_dir}/app.yaml",
            io.BytesIO(app_yaml_content.encode()),
            format=ImportFormat.AUTO,
            overwrite=True,
        )
        _ok("app.yaml uploaded")
    except Exception as exc:
        _err(f"app.yaml upload failed: {exc}")
        raise SystemExit(1) from exc

    # ---- 6. Generate and upload requirements.txt ---------------------------
    _step("Generating requirements.txt ...")
    try:
        w.workspace.upload(
            f"{app_workspace_dir}/requirements.txt",
            io.BytesIO(_REQUIREMENTS_TXT.encode()),
            format=ImportFormat.AUTO,
            overwrite=True,
        )
        _ok("requirements.txt uploaded")
    except Exception as exc:
        _err(f"requirements.txt upload failed: {exc}")
        raise SystemExit(1) from exc

    # ---- 7. Create Databricks App (or reuse existing) -----------------------
    _step("Creating Databricks App ...")
    app_url = ""
    try:
        existing_app = w.apps.get(app_name)
        app_url = getattr(existing_app, "url", None) or ""
        _ok(f"App already exists: {app_name} -- skipping creation")
    except Exception:
        _info("App not found, creating (this may take a few minutes) ...")
        try:
            created_app = w.apps.create_and_wait(
                app=apps.App(
                    name=app_name,
                    description="Secure Data Movement -- PII-aware data copy with masking",
                ),
            )
            app_url = getattr(created_app, "url", None) or ""
            _ok(f"App created: {app_name}")
        except Exception as exc:
            _err(f"App creation failed: {exc}")
            raise SystemExit(1) from exc

    # ---- 8. Deploy App -----------------------------------------------------
    _step("Deploying App (this may take a few minutes) ...")
    try:
        deployment = w.apps.deploy_and_wait(
            app_name=app_name,
            app_deployment=apps.AppDeployment(
                source_code_path=app_workspace_dir,
                mode=apps.AppDeploymentMode.SNAPSHOT,
            ),
        )
        _ok(f"Deployment complete  --  ID: {deployment.deployment_id}")
    except Exception as deploy_exc:
        if "fatal error" in str(deploy_exc).lower():
            _info("App is in a fatal state -- deleting and recreating ...")
            try:
                w.apps.delete_and_wait(app_name)
                _info("Deleted broken app, recreating ...")
                recreated_app = w.apps.create_and_wait(
                    app=apps.App(
                        name=app_name,
                        description="Secure Data Movement -- PII-aware data copy with masking",
                    ),
                )
                app_url = getattr(recreated_app, "url", None) or ""
                _ok(f"App recreated: {app_name}")

                deployment = w.apps.deploy_and_wait(
                    app_name=app_name,
                    app_deployment=apps.AppDeployment(
                        source_code_path=app_workspace_dir,
                        mode=apps.AppDeploymentMode.SNAPSHOT,
                    ),
                )
                _ok(f"Deployment complete  --  ID: {deployment.deployment_id}")
            except Exception as recreate_exc:
                _err(f"App recreate/deploy failed: {recreate_exc}")
                raise SystemExit(1) from recreate_exc
        else:
            _err(f"App deployment failed: {deploy_exc}")
            raise SystemExit(1) from deploy_exc

    # ---- 9. Initialise config table ----------------------------------------
    _step("Initialising config table ...")
    try:
        ddl = _CONFIG_TABLE_DDL.format(full_table_name=full_config_table)
        stmt = w.statement_execution.execute_statement(
            statement=ddl,
            warehouse_id=warehouse_id,
            wait_timeout="30s",
        )
        if stmt.status and stmt.status.state == StatementState.SUCCEEDED:
            _ok(f"Config table ready: {full_config_table}")
        else:
            err_msg = ""
            if stmt.status and stmt.status.error:
                err_msg = stmt.status.error.message
            _err(f"Config table DDL failed: {err_msg}")
    except Exception as exc:
        _err(f"Config table initialisation failed: {exc}")
        # Non-fatal -- the app creates it on first save anyway.
        click.echo("   (the app will auto-create the table on first use)")

    # ---- 10. Summary -------------------------------------------------------
    click.echo(click.style("\n=== Installation Complete ===\n", fg="green", bold=True))
    click.echo(f"  Workspace path  : {ws_root}")
    click.echo(f"  App name        : {app_name}")
    click.echo(f"  App URL         : {app_url or '(check Databricks UI)'}")
    click.echo(f"  Job ID          : {job_id}")
    click.echo(f"  Job name        : {workflow_name}")
    click.echo(f"  Notebook        : {notebook_workspace_path}")
    click.echo(f"  App source      : {app_workspace_dir}")
    click.echo(f"  Config table    : {full_config_table}")
    click.echo(f"  Warehouse ID    : {warehouse_id}")
    click.echo(f"  AI model        : {model_name}")
    click.echo()


@cli.command()
@click.option("--catalog", default=None, help="Override catalog.")
@click.option("--schema", default=None, help="Override schema.")
@click.option("--config-table", default=None, help="Override config table.")
@click.option("--max-threads", default=None, type=int, help="Max parallel threads.")
def run(
    catalog: Optional[str],
    schema: Optional[str],
    config_table: Optional[str],
    max_threads: Optional[int],
) -> None:
    """Run data movement locally for all active configurations."""
    from .cli import run_data_movement

    result = run_data_movement(
        catalog=catalog,
        schema=schema,
        config_table=config_table,
        max_threads=max_threads,
    )

    if result["failed"] > 0:
        raise SystemExit(1)
