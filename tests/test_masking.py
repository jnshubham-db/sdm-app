"""Tests for masking module.

This module tests SQL generation for masking and table creation.
"""

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

from src.sdm.masking import (
    build_ctas_statement,
    build_filter_condition,
    build_masked_column_expression,
    build_select_statement_with_masking,
    build_view_statement,
    generate_ddl_statements,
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
        target_view="catalog.schema.target_view",
        filter_column="created_at",
        lookback_days=7,
        mask_columns=["email", "phone"],
        mask_algorithm="hash"
    )


def test_build_masked_column_expression_hash() -> None:
    """Test building masked column expression with hash algorithm."""
    expr = build_masked_column_expression("email", "hash")
    assert "sha2" in expr.lower()
    assert "email" in expr


def test_build_masked_column_expression_partial() -> None:
    """Test building masked column expression with partial algorithm."""
    expr = build_masked_column_expression("phone", "partial")
    assert "mask" in expr.lower()
    assert "phone" in expr


def test_build_masked_column_expression_full() -> None:
    """Test building masked column expression with full algorithm."""
    expr = build_masked_column_expression("ssn", "full")
    assert "regexp_replace" in expr.lower()
    assert "ssn" in expr


def test_build_masked_column_expression_aes() -> None:
    """Test building masked column expression with AES algorithm."""
    expr = build_masked_column_expression("credit_card", "aes", "base64secret")
    assert "aes_encrypt" in expr.lower()
    assert "credit_card" in expr


def test_build_filter_condition_with_column() -> None:
    """Test building filter condition with specified column."""
    condition = build_filter_condition("catalog.schema.table", "created_at", 30)
    assert "created_at" in condition
    assert "date_sub" in condition
    assert "30" in condition


def test_build_filter_condition_without_column(mocker: "MockerFixture") -> None:
    """Test building filter condition without specified column.
    
    Args:
        mocker: pytest-mock fixture
    """
    with patch('src.sdm.masking.find_date_column', return_value=None):
        condition = build_filter_condition("catalog.schema.table", None, 7)
    
    assert "LIMIT" in condition


def test_build_select_statement_with_masking() -> None:
    """Test building SELECT statement with masking."""
    with patch('src.sdm.masking.get_all_column_names', return_value=["id", "email", "phone"]):
        select_stmt = build_select_statement_with_masking(
            "catalog.schema.source",
            ["email", "phone"],
            "hash"
        )
    
    assert "SELECT" in select_stmt
    assert "sha2" in select_stmt.lower()
    assert "FROM catalog.schema.source" in select_stmt


def test_build_ctas_statement(sample_config: TableConfig) -> None:
    """Test building CTAS statement.
    
    Args:
        sample_config: Sample TableConfig
    """
    with patch('src.sdm.masking.get_all_column_names', return_value=["id", "email", "phone"]):
        ctas = build_ctas_statement(sample_config)
    
    assert "CREATE OR REPLACE TABLE" in ctas
    assert sample_config.target_table in ctas
    assert "WHERE" in ctas


def test_build_view_statement(sample_config: TableConfig) -> None:
    """Test building VIEW statement.
    
    Args:
        sample_config: Sample TableConfig
    """
    view_ddl = build_view_statement(sample_config)
    
    assert view_ddl is not None
    assert "CREATE OR REPLACE VIEW" in view_ddl
    assert sample_config.target_view in view_ddl
    assert sample_config.target_table in view_ddl


def test_build_view_statement_no_view() -> None:
    """Test building VIEW statement when no view specified."""
    config = TableConfig(
        source_table="catalog.schema.source",
        target_table="catalog.schema.target",
        mask_columns=[],
        mask_algorithm="hash"
    )
    
    view_ddl = build_view_statement(config)
    assert view_ddl is None


def test_generate_ddl_statements(sample_config: TableConfig) -> None:
    """Test generating both DDL statements.
    
    Args:
        sample_config: Sample TableConfig
    """
    with patch('src.sdm.masking.get_all_column_names', return_value=["id", "email", "phone"]):
        config = generate_ddl_statements(sample_config)
    
    assert config.table_ddl is not None
    assert config.view_ddl is not None
    assert "CREATE OR REPLACE TABLE" in config.table_ddl
    assert "CREATE OR REPLACE VIEW" in config.view_ddl

