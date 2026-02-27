"""SQL generation for data masking and table creation.

This module generates CREATE TABLE AS SELECT (CTAS) and CREATE VIEW statements
with appropriate masking logic applied to sensitive columns.
"""

from typing import List, Optional

from .config import settings
from .models import TableConfig
from .table_service import find_date_column, get_all_column_names


def build_filter_condition(
    source_table: str,
    filter_column: Optional[str],
    lookback_days: Optional[int],
    use_limit: bool = False,
    limit_rows: Optional[int] = 1000,
    use_custom_filter: bool = False,
    custom_filter: Optional[str] = None
) -> str:
    """Build a WHERE clause filter condition for data selection.
    
    Args:
        source_table: Fully qualified source table name
        filter_column: Column to use for filtering
        lookback_days: Number of days to look back
        use_limit: If True, use LIMIT instead of date filtering
        limit_rows: Number of rows to limit (when use_limit is True)
        use_custom_filter: If True, use custom WHERE condition
        custom_filter: Custom WHERE clause (without WHERE keyword)
    
    Returns:
        SQL WHERE clause condition or LIMIT clause
    """
    # Priority 1: Custom filter (replaces all other filters)
    if use_custom_filter and custom_filter:
        return f"WHERE {custom_filter}"
    
    # Priority 2: Limit-based filtering
    if use_limit:
        return f"LIMIT {limit_rows or 1000}"
    
    # Priority 3: Date-based filtering
    if filter_column is None:
        # Try to find a date column automatically
        first_date_col = find_date_column(source_table)
        if first_date_col:
            days = lookback_days or 7
            return f"WHERE {first_date_col} >= date_sub(current_date(), {days})"
        else:
            # No date column found, use LIMIT
            return f"LIMIT {limit_rows or 1000}"
    else:
        # Use specified filter column
        days = lookback_days or 7
        return f"WHERE {filter_column} >= date_sub(current_date(), {days})"


def build_masked_column_expression(
    column_name: str,
    mask_algorithm: str,
    secret_value: Optional[str] = None
) -> str:
    """Build SQL expression for masking a single column.
    
    Args:
        column_name: Name of the column to mask
        mask_algorithm: Masking algorithm (hash, partial, aes, full)
        secret_value: Base64-encoded secret for AES encryption
    
    Returns:
        SQL expression for the masked column
    """
    algorithm = mask_algorithm.lower()
    
    if algorithm == 'hash':
        # SHA-256 hashing
        return f"sha2(CAST({column_name} AS STRING), 256) AS {column_name}"
    
    elif algorithm == 'partial':
        # Partial masking using Spark's mask() function
        return f"mask({column_name}) AS {column_name}"
    
    elif algorithm == 'aes':
        # AES-GCM encryption
        if not secret_value:
            raise ValueError("AES encryption requires a secret value")
        return (
            f"base64(aes_encrypt(CAST({column_name} AS STRING), "
            f"unbase64('{secret_value}'), 'GCM')) AS {column_name}"
        )
    
    else:
        # Full masking (default) - replace all characters with *
        return f"regexp_replace(CAST({column_name} AS STRING), '.', '*') AS {column_name}"


def build_select_statement_with_masking(
    source_table: str,
    mask_columns: List[str],
    mask_algorithm: str,
    secret_value: Optional[str] = None
) -> str:
    """Build SELECT statement with masking logic applied.
    
    Args:
        source_table: Fully qualified source table name
        mask_columns: List of column names to mask
        mask_algorithm: Masking algorithm to apply
        secret_value: Base64-encoded secret for AES encryption
    
    Returns:
        SELECT statement with masking applied
    
    Raises:
        Exception: If columns cannot be retrieved
    """
    if not mask_columns:
        # No masking needed
        return f"SELECT * FROM {source_table}"
    
    # Get all columns from the source table
    all_columns = get_all_column_names(source_table)
    
    if not all_columns:
        # Fallback to SELECT *
        return f"SELECT * FROM {source_table}"
    
    # Build SELECT column list with masking
    select_columns: List[str] = []
    
    for column in all_columns:
        if column in mask_columns:
            # Apply masking to this column
            masked_expr = build_masked_column_expression(
                column,
                mask_algorithm,
                secret_value
            )
            select_columns.append(masked_expr)
        else:
            # Keep column as-is
            select_columns.append(column)
    
    return f"SELECT {', '.join(select_columns)} FROM {source_table}"


def build_ctas_statement(config: TableConfig, secret_value: Optional[str] = None) -> str:
    """Build CREATE TABLE AS SELECT statement with masking.
    
    Args:
        config: TableConfig with source/target table and masking settings
        secret_value: Base64-encoded secret for AES encryption
    
    Returns:
        Complete CREATE OR REPLACE TABLE AS SELECT statement
    """
    # Build SELECT statement with masking
    select_statement = build_select_statement_with_masking(
        config.source_table,
        config.mask_columns,
        config.mask_algorithm,
        secret_value
    )
    
    # Build filter condition
    filter_condition = build_filter_condition(
        config.source_table,
        config.filter_column,
        config.lookback_days,
        config.use_limit,
        config.limit_rows,
        config.use_custom_filter,
        config.custom_filter
    )
    
    # Build complete CTAS statement
    # Note: filter_condition already includes WHERE or LIMIT keyword
    if filter_condition:
        ctas = f"""CREATE OR REPLACE TABLE {config.target_table} AS
{select_statement}
{filter_condition}"""
    else:
        ctas = f"""CREATE OR REPLACE TABLE {config.target_table} AS
{select_statement}"""
    
    return ctas


def build_view_statement(config: TableConfig) -> Optional[str]:
    """Build CREATE VIEW statement.
    
    If target_view is specified in the config, creates a view that selects
    all columns from the target table. The view is simply a pointer to the table
    without any additional filtering or masking.
    
    Args:
        config: TableConfig with target_table and optional target_view
    
    Returns:
        CREATE OR REPLACE VIEW statement, or None if no view specified
    """
    if not config.target_view:
        return None
    
    # Extract just the view name from the full qualified name
    view_parts = config.target_view.split('.')
    if len(view_parts) == 3:
        view_name = view_parts[2]  # Get just the view name without catalog.schema
    else:
        view_name = config.target_view
    
    view_ddl = f"""CREATE OR REPLACE VIEW {config.target_view} AS
SELECT * FROM {config.target_table}"""
    
    return view_ddl


def generate_ddl_statements(
    config: TableConfig,
    secret_value: Optional[str] = None
) -> TableConfig:
    """Generate both table and view DDL statements for a configuration.
    
    This function updates the config object with generated table_ddl and view_ddl.
    
    Args:
        config: TableConfig to generate DDL for
        secret_value: Base64-encoded secret for AES encryption
    
    Returns:
        Updated TableConfig with table_ddl and view_ddl populated
    """
    # Generate CTAS statement
    config.table_ddl = build_ctas_statement(config, secret_value)
    
    # Generate VIEW statement if target_view is specified
    config.view_ddl = build_view_statement(config)
    
    return config

