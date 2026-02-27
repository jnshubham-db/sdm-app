"""Tests for PII detector module.

This module tests the AI-based PII detection functionality.
"""

from typing import TYPE_CHECKING

import pytest
from unittest.mock import MagicMock, patch

from src.sdm.models import ColumnInfo
from src.sdm.pii_detector import detect_pii_columns, get_sensitive_columns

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
    
    # Mock table columns
    mock_column1 = mocker.MagicMock()
    mock_column1.name = "user_id"
    mock_column1.type_text = "INT"
    mock_column1.comment = "User ID"
    
    mock_column2 = mocker.MagicMock()
    mock_column2.name = "email"
    mock_column2.type_text = "STRING"
    mock_column2.comment = "User email address"
    
    mock_table = mocker.MagicMock()
    mock_table.columns = [mock_column1, mock_column2]
    
    mock_client.tables.get.return_value = mock_table
    
    return mock_client


@pytest.fixture
def mock_dspy(mocker: "MockerFixture") -> MagicMock:
    """Mock DSPy module.
    
    Args:
        mocker: pytest-mock fixture
    
    Returns:
        Mocked DSPy module
    """
    mock_dspy = mocker.MagicMock()
    
    # Mock labeler results
    mock_result1 = mocker.MagicMock()
    mock_result1.column_name = "user_id"
    mock_result1.data_type = "INT"
    mock_result1.comment = "User ID"
    mock_result1.label = "Non-sensitive"
    mock_result1.category = "Identifier"
    mock_result1.reasoning = "Primary key, not PII"
    mock_result1.confidence = "95"
    
    mock_result2 = mocker.MagicMock()
    mock_result2.column_name = "email"
    mock_result2.data_type = "STRING"
    mock_result2.comment = "User email address"
    mock_result2.label = "PII"
    mock_result2.category = "Email"
    mock_result2.reasoning = "Contains personal email"
    mock_result2.confidence = "98"
    
    mock_pred = mocker.MagicMock()
    mock_pred.results = [mock_result1, mock_result2]
    
    mock_labeler = mocker.MagicMock(return_value=mock_pred)
    mock_dspy.Predict.return_value = mock_labeler
    
    return mock_dspy


def test_detect_pii_columns(
    mocker: "MockerFixture",
    mock_workspace_client: MagicMock,
    mock_dspy: MagicMock
) -> None:
    """Test PII column detection.
    
    Args:
        mocker: pytest-mock fixture
        mock_workspace_client: Mocked WorkspaceClient
        mock_dspy: Mocked DSPy module
    """
    with patch('src.sdm.pii_detector.WorkspaceClient', return_value=mock_workspace_client):
        with patch('src.sdm.pii_detector.dspy', mock_dspy):
            with patch('src.sdm.pii_detector.dspy.LM'):
                with patch('src.sdm.pii_detector.dspy.configure'):
                    columns = detect_pii_columns("catalog", "schema", "table")
    
    assert len(columns) == 2
    assert isinstance(columns[0], ColumnInfo)
    assert columns[1].is_sensitive is True
    assert columns[1].column_name == "email"


def test_get_sensitive_columns(
    mocker: "MockerFixture",
    mock_workspace_client: MagicMock,
    mock_dspy: MagicMock
) -> None:
    """Test getting only sensitive column names.
    
    Args:
        mocker: pytest-mock fixture
        mock_workspace_client: Mocked WorkspaceClient
        mock_dspy: Mocked DSPy module
    """
    with patch('src.sdm.pii_detector.WorkspaceClient', return_value=mock_workspace_client):
        with patch('src.sdm.pii_detector.dspy', mock_dspy):
            with patch('src.sdm.pii_detector.dspy.LM'):
                with patch('src.sdm.pii_detector.dspy.configure'):
                    sensitive_cols = get_sensitive_columns("catalog", "schema", "table")
    
    assert len(sensitive_cols) == 1
    assert "email" in sensitive_cols

