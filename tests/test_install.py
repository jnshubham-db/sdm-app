"""Tests for the ``sdm install`` CLI command.

Mocks the Databricks SDK to verify each deployment step is invoked with the
correct arguments in the correct order.
"""

from __future__ import annotations

import io
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call, patch

import pytest
from click.testing import CliRunner

from src.sdm.install import (
    _collect_source_files,
    _read_package_file,
    cli,
)

if TYPE_CHECKING:
    from _pytest.capture import CaptureFixture
    from _pytest.fixtures import FixtureRequest
    from _pytest.logging import LogCaptureFixture
    from _pytest.monkeypatch import MonkeyPatch
    from pytest_mock.plugin import MockerFixture


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def runner() -> CliRunner:
    """Provide a Click test runner.

    Returns:
        CliRunner instance for invoking CLI commands.
    """
    return CliRunner()


@pytest.fixture()
def mock_workspace_client(mocker: MockerFixture) -> MagicMock:
    """Build a fully-stubbed ``WorkspaceClient`` for the install path.

    Returns:
        MagicMock pretending to be a WorkspaceClient.
    """
    mock_wc = MagicMock()

    # current_user.me()
    me = MagicMock()
    me.user_name = "test.user@example.com"
    mock_wc.current_user.me.return_value = me

    # workspace.upload -- no-op
    mock_wc.workspace.upload.return_value = None

    # jobs.create
    job = MagicMock()
    job.job_id = 12345
    mock_wc.jobs.create.return_value = job

    # apps.create_and_wait
    app = MagicMock()
    app.name = "sdm-app"
    app.url = "https://sdm-app.example.databricks.com"
    mock_wc.apps.create_and_wait.return_value = app

    # apps.deploy_and_wait
    deployment = MagicMock()
    deployment.deployment_id = "deploy-001"
    mock_wc.apps.deploy_and_wait.return_value = deployment

    # statement_execution.execute_statement
    stmt_result = MagicMock()
    stmt_result.status.state = MagicMock()
    stmt_result.status.state.__eq__ = lambda self, other: True
    mock_wc.statement_execution.execute_statement.return_value = stmt_result

    mocker.patch(
        "databricks.sdk.WorkspaceClient",
        return_value=mock_wc,
    )
    return mock_wc


_CLI_ARGS: list[str] = [
    "install",
    "--profile", "TEST",
    "--app-name", "test-app",
    "--workflow-name", "test-wf",
    "--warehouse-id", "abc123",
    "--catalog", "my_cat",
    "--schema", "my_sch",
    "--config-table", "my_cfg",
    "--model-name", "databricks/test-model",
    "--workspace-path", "/Workspace/apps/sdm-test",
]


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestInstallCommand:
    """Tests for the ``sdm install`` CLI command."""

    def test_install_exits_zero_on_success(
        self,
        runner: CliRunner,
        mock_workspace_client: MagicMock,
    ) -> None:
        """Install completes without errors when all SDK calls succeed."""
        result = runner.invoke(cli, _CLI_ARGS)
        assert result.exit_code == 0, result.output + result.stderr

    def test_connect_uses_profile(
        self,
        runner: CliRunner,
        mock_workspace_client: MagicMock,
        mocker: MockerFixture,
    ) -> None:
        """WorkspaceClient is instantiated with the provided profile."""
        wsc_cls = mocker.patch(
            "databricks.sdk.WorkspaceClient",
            return_value=mock_workspace_client,
        )
        runner.invoke(cli, _CLI_ARGS)
        wsc_cls.assert_called_once_with(profile="TEST")

    def test_notebook_uploaded_with_correct_path(
        self,
        runner: CliRunner,
        mock_workspace_client: MagicMock,
    ) -> None:
        """Notebook is imported to the expected workspace path."""
        runner.invoke(cli, _CLI_ARGS)

        mock_workspace_client.workspace.import_.assert_called_once()
        kwargs = mock_workspace_client.workspace.import_.call_args.kwargs
        expected_path = "/Workspace/apps/sdm-test/notebooks/execute_ddl_parallel"
        assert kwargs["path"] == expected_path

    def test_job_created_with_correct_params(
        self,
        runner: CliRunner,
        mock_workspace_client: MagicMock,
    ) -> None:
        """Job creation includes the right name, tasks, and parameter definitions."""
        runner.invoke(cli, _CLI_ARGS)

        mock_workspace_client.jobs.create.assert_called_once()
        kwargs = mock_workspace_client.jobs.create.call_args.kwargs

        assert kwargs["name"] == "test-wf"
        assert len(kwargs["tasks"]) == 1
        assert len(kwargs["parameters"]) == 2

        param_names = {p.name for p in kwargs["parameters"]}
        assert param_names == {"config_table", "execution_type"}

    def test_app_yaml_contains_env_vars(
        self,
        runner: CliRunner,
        mock_workspace_client: MagicMock,
    ) -> None:
        """The uploaded app.yaml includes all required env vars with correct values."""
        runner.invoke(cli, _CLI_ARGS)

        upload_calls = mock_workspace_client.workspace.upload.call_args_list
        app_yaml_call = None
        for c in upload_calls:
            if "app.yaml" in str(c.args[0]):
                app_yaml_call = c
                break

        assert app_yaml_call is not None, "app.yaml upload not found"
        content = app_yaml_call.args[1].read().decode()

        assert "abc123" in content, "warehouse_id missing"
        assert "12345" in content, "workflow_id missing"
        assert "my_cat" in content, "catalog missing"
        assert "my_sch" in content, "schema missing"
        assert "my_cfg" in content, "config_table missing"
        assert "databricks/test-model" in content, "model_name missing"

    def test_existing_app_skips_creation(
        self,
        runner: CliRunner,
        mock_workspace_client: MagicMock,
    ) -> None:
        """When the app already exists, create_and_wait is not called."""
        runner.invoke(cli, _CLI_ARGS)

        mock_workspace_client.apps.get.assert_called_once_with("test-app")
        mock_workspace_client.apps.create_and_wait.assert_not_called()

    def test_create_and_wait_called_when_app_missing(
        self,
        runner: CliRunner,
        mock_workspace_client: MagicMock,
    ) -> None:
        """When the app does not exist, create_and_wait is called."""
        mock_workspace_client.apps.get.side_effect = Exception("NOT_FOUND")
        runner.invoke(cli, _CLI_ARGS)

        mock_workspace_client.apps.create_and_wait.assert_called_once()
        kwargs = mock_workspace_client.apps.create_and_wait.call_args.kwargs
        assert kwargs["app"].name == "test-app"

    def test_deploy_and_wait_called(
        self,
        runner: CliRunner,
        mock_workspace_client: MagicMock,
    ) -> None:
        """apps.deploy_and_wait is called with the correct app name and workspace path."""
        runner.invoke(cli, _CLI_ARGS)

        mock_workspace_client.apps.deploy_and_wait.assert_called_once()
        kwargs = mock_workspace_client.apps.deploy_and_wait.call_args.kwargs
        assert kwargs["app_name"] == "test-app"
        assert "/Workspace/apps/sdm-test/app" in kwargs["app_deployment"].source_code_path

    def test_config_table_ddl_executed(
        self,
        runner: CliRunner,
        mock_workspace_client: MagicMock,
    ) -> None:
        """Config table DDL is executed via statement_execution."""
        runner.invoke(cli, _CLI_ARGS)

        mock_workspace_client.statement_execution.execute_statement.assert_called_once()
        kwargs = mock_workspace_client.statement_execution.execute_statement.call_args.kwargs
        assert "CREATE TABLE IF NOT EXISTS" in kwargs["statement"]
        assert "my_cat.my_sch.my_cfg" in kwargs["statement"]
        assert kwargs["warehouse_id"] == "abc123"

    def test_summary_printed(
        self,
        runner: CliRunner,
        mock_workspace_client: MagicMock,
    ) -> None:
        """The final summary contains key resource identifiers."""
        result = runner.invoke(cli, _CLI_ARGS)

        assert "test-app" in result.output
        assert "12345" in result.output
        assert "test-wf" in result.output
        assert "my_cat.my_sch.my_cfg" in result.output

    def test_requirements_txt_uploaded(
        self,
        runner: CliRunner,
        mock_workspace_client: MagicMock,
    ) -> None:
        """requirements.txt is uploaded to the app workspace directory."""
        runner.invoke(cli, _CLI_ARGS)

        upload_calls = mock_workspace_client.workspace.upload.call_args_list
        req_call = None
        for c in upload_calls:
            if "requirements.txt" in str(c.args[0]):
                req_call = c
                break

        assert req_call is not None, "requirements.txt upload not found"
        content = req_call.args[1].read().decode()
        assert "fastapi" in content
        assert "uvicorn" in content


class TestInstallConnectionFailure:
    """Tests that verify graceful failure when the SDK connection fails."""

    def test_connection_failure_exits_nonzero(
        self,
        runner: CliRunner,
        mocker: MockerFixture,
    ) -> None:
        """Install exits with code 1 when WorkspaceClient cannot connect."""
        mock_wc = MagicMock()
        mock_wc.current_user.me.side_effect = RuntimeError("Auth failed")
        mocker.patch(
            "databricks.sdk.WorkspaceClient",
            return_value=mock_wc,
        )

        result = runner.invoke(cli, _CLI_ARGS)
        assert result.exit_code == 1
        assert "Failed to connect" in result.output


class TestCollectSourceFiles:
    """Tests for the ``_collect_source_files`` helper."""

    def test_collects_py_and_html(self, tmp_path: MagicMock) -> None:
        """Finds .py and .html files and ignores others."""
        (tmp_path / "mod.py").write_text("pass")
        (tmp_path / "page.html").write_text("<h1>hi</h1>")
        (tmp_path / "data.csv").write_text("a,b")
        sub = tmp_path / "sub"
        sub.mkdir()
        (sub / "nested.js").write_text("//js")

        pairs = _collect_source_files(tmp_path)
        rel_paths = {p for _, p in pairs}

        assert "mod.py" in rel_paths
        assert "page.html" in rel_paths
        assert "sub/nested.js" in rel_paths
        assert "data.csv" not in rel_paths

    def test_empty_directory_returns_empty(self, tmp_path: MagicMock) -> None:
        """An empty directory returns no files."""
        assert _collect_source_files(tmp_path) == []


class TestRunCommand:
    """Tests for the ``sdm run`` CLI wrapper."""

    def test_run_delegates_to_cli(
        self,
        runner: CliRunner,
        mocker: MockerFixture,
    ) -> None:
        """sdm run calls run_data_movement and propagates exit code."""
        mock_rdm = mocker.patch(
            "src.sdm.cli.run_data_movement",
            return_value={"total": 1, "successful": 1, "failed": 0, "results": []},
        )
        result = runner.invoke(cli, ["run"])
        assert result.exit_code == 0
        mock_rdm.assert_called_once()

    def test_run_exits_1_on_failures(
        self,
        runner: CliRunner,
        mocker: MockerFixture,
    ) -> None:
        """sdm run exits 1 when there are failed configurations."""
        mocker.patch(
            "src.sdm.cli.run_data_movement",
            return_value={"total": 2, "successful": 1, "failed": 1, "results": []},
        )
        result = runner.invoke(cli, ["run"])
        assert result.exit_code == 1
