"""Tests for table service module.

This module tests table operations using Databricks SDK.
"""

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

from src.sdm.models import ColumnInfo
from src.sdm.table_service import (
    find_date_column,
    get_all_column_names,
    get_table_columns,
    list_tables,
)

if TYPE_CHECKING:
    from pytest_mock.plugin import MockerFixture


@pytest.fixture
def mock_workspace_client(mocker: "MockerFixture") -> MagicMock:
    """Mock Databricks WorkspaceClient.
    
    Args:
        mocker: pytest-mock fixture
    
    Returns:
        Mocked WorkspaceClient
    """
    mock_client = mocker.MagicMock()
    
    # Mock table list
    mock_table1 = mocker.MagicMock()
    mock_table1.name = "table1"
    
    mock_table2 = mocker.MagicMock()
    mock_table2.name = "table2"
    
    mock_client.tables.list.return_value = [mock_table1, mock_table2]
    
    # Mock table columns
    mock_column1 = mocker.MagicMock()
    mock_column1.name = "id"
    mock_column1.type_text = "INT"
    mock_column1.comment = "ID"
    
    mock_column2 = mocker.MagicMock()
    mock_column2.name = "created_at"
    mock_column2.type_text = "TIMESTAMP"
    mock_column2.comment = "Creation timestamp"
    
    mock_table_info = mocker.MagicMock()
    mock_table_info.columns = [mock_column1, mock_column2]
    
    mock_client.tables.get.return_value = mock_table_info
    
    return mock_client


def test_list_tables(mock_workspace_client: MagicMock) -> None:
    """Test listing tables.
    
    Args:
        mock_workspace_client: Mocked WorkspaceClient
    """
    with patch('src.sdm.table_service.WorkspaceClient', return_value=mock_workspace_client):
        tables = list_tables("catalog", "schema")
    
    assert len(tables) == 2
    assert "table1" in tables
    assert "table2" in tables


def test_get_all_column_names(mock_workspace_client: MagicMock) -> None:
    """Test getting all column names.
    
    Args:
        mock_workspace_client: Mocked WorkspaceClient
    """
    with patch('src.sdm.table_service.WorkspaceClient', return_value=mock_workspace_client):
        columns = get_all_column_names("catalog.schema.table")
    
    assert len(columns) == 2
    assert "id" in columns
    assert "created_at" in columns


def test_find_date_column(mock_workspace_client: MagicMock) -> None:
    """Test finding date column.
    
    Args:
        mock_workspace_client: Mocked WorkspaceClient
    """
    with patch('src.sdm.table_service.WorkspaceClient', return_value=mock_workspace_client):
        date_col = find_date_column("catalog.schema.table")
    
    assert date_col == "created_at"


def test_get_table_columns_without_ai(mock_workspace_client: MagicMock) -> None:
    """Test getting table columns without AI detection.
    
    Args:
        mock_workspace_client: Mocked WorkspaceClient
    """
    with patch('src.sdm.table_service.WorkspaceClient', return_value=mock_workspace_client):
        columns = get_table_columns("catalog.schema.table", include_ai_detection=False)
    
    assert len(columns) == 2
    assert isinstance(columns[0], ColumnInfo)
    assert columns[0].column_name == "id"
    assert columns[0].is_sensitive is False

