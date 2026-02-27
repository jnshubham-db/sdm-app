"""Tests for configuration service module.

This module tests Delta table configuration CRUD operations.
"""

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

from src.sdm.config_service import (
    get_all_configs,
    save_config,
    update_config_status,
)
from src.sdm.models import TableConfig

if TYPE_CHECKING:
    from pytest_mock.plugin import MockerFixture


@pytest.fixture
def sample_config() -> TableConfig:
    """Create a sample TableConfig for testing.
    
    Returns:
        Sample TableConfig object
    """
    return TableConfig(
        source_table="catalog.schema.source",
        target_table="catalog.schema.target",
        filter_column="created_at",
        lookback_days=7,
        mask_columns=["email", "phone"],
        mask_algorithm="hash",
        table_ddl="CREATE TABLE ...",
        view_ddl="CREATE VIEW ...",
        is_active=True
    )


@pytest.fixture
def mock_execute_sql(mocker: "MockerFixture") -> MagicMock:
    """Mock the execute_sql function.
    
    Args:
        mocker: pytest-mock fixture
    
    Returns:
        Mocked execute_sql function
    """
    mock_func = mocker.MagicMock()
    
    # Mock response for get_all_configs
    mock_func.return_value = [
        {
            'id': 1,
            'source_table': 'catalog.schema.source',
            'target_table': 'catalog.schema.target',
            'filter_column': 'created_at',
            'lookback_days': 7,
            'mask_columns': 'email,phone',
            'mask_algorithm': 'hash',
            'table_ddl': 'CREATE TABLE ...',
            'view_ddl': 'CREATE VIEW ...',
            'is_active': True
        }
    ]
    
    return mock_func


def test_save_config(sample_config: TableConfig, mock_execute_sql: MagicMock) -> None:
    """Test saving a configuration.
    
    Args:
        sample_config: Sample TableConfig
        mock_execute_sql: Mocked execute_sql function
    """
    # Mock the ID retrieval after insert
    mock_execute_sql.side_effect = [
        [],  # INSERT result
        [{'id': 1}]  # SELECT result
    ]
    
    with patch('src.sdm.config_service.execute_sql', mock_execute_sql):
        config_id = save_config(sample_config)
    
    assert config_id == 1
    assert mock_execute_sql.call_count == 2


def test_get_all_configs(mock_execute_sql: MagicMock) -> None:
    """Test retrieving all configurations.
    
    Args:
        mock_execute_sql: Mocked execute_sql function
    """
    with patch('src.sdm.config_service.execute_sql', mock_execute_sql):
        configs = get_all_configs()
    
    assert len(configs) == 1
    assert isinstance(configs[0], TableConfig)
    assert configs[0].source_table == 'catalog.schema.source'
    assert configs[0].mask_columns == ['email', 'phone']


def test_update_config_status(mock_execute_sql: MagicMock) -> None:
    """Test updating configuration status.
    
    Args:
        mock_execute_sql: Mocked execute_sql function
    """
    with patch('src.sdm.config_service.execute_sql', mock_execute_sql):
        update_config_status(1, False)
    
    mock_execute_sql.assert_called_once()

