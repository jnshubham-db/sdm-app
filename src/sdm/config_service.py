"""Configuration table management using Databricks SDK.

This module provides CRUD operations for the SDM configuration Delta table
using Databricks SDK's SQL execution API.
"""

from typing import List, Optional

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementState

from .config import settings
from .models import TableConfig


def get_workspace_client() -> WorkspaceClient:
    """Get an authenticated Databricks workspace client.
    
    Returns:
        WorkspaceClient instance configured with OAuth credentials
    """
    return WorkspaceClient()


def execute_sql(sql: str, warehouse_id: Optional[str] = None) -> List[dict]:
    """Execute a SQL statement and return results.
    
    Args:
        sql: SQL statement to execute
        warehouse_id: Optional SQL warehouse ID (uses default from config if not specified)
    
    Returns:
        List of result rows as dictionaries
    
    Raises:
        Exception: If warehouse_id is not configured or SQL execution fails
    """
    client = get_workspace_client()
    
    # Use warehouse_id from config if not provided
    if not warehouse_id:
        warehouse_id = settings.databricks_warehouse_id
        if not warehouse_id:
            raise Exception(
                "SQL warehouse ID is not configured. "
                "Please set DATABRICKS_WAREHOUSE_ID in your .env file."
            )
    
    try:
        # Execute statement
        response = client.statement_execution.execute_statement(
            statement=sql,
            warehouse_id=warehouse_id,
            wait_timeout="30s"
        )
        
        # Check if statement succeeded
        if response.status and response.status.state == StatementState.SUCCEEDED:
            # Parse results
            results = []
            if response.result and response.result.data_array:
                # Get column names
                columns = []
                if response.manifest and response.manifest.schema and response.manifest.schema.columns:
                    columns = [col.name for col in response.manifest.schema.columns]
                
                # Convert rows to dictionaries
                for row in response.result.data_array:
                    row_dict = {}
                    for i, value in enumerate(row):
                        col_name = columns[i] if i < len(columns) else f"col_{i}"
                        row_dict[col_name] = value
                    results.append(row_dict)
            
            return results
        else:
            error_msg = "Unknown error"
            if response.status and response.status.error:
                error_msg = response.status.error.message
            raise Exception(f"SQL execution failed: {error_msg}")
    
    except Exception as e:
        raise Exception(f"Failed to execute SQL: {str(e)}")


def initialize_config_table() -> None:
    """Create the configuration table if it doesn't exist.
    
    Creates a Delta table with the schema:
    - id: BIGINT (generated identity)
    - source_table: STRING
    - target_table: STRING
    - filter_column: STRING
    - lookback_days: INT
    - mask_columns: STRING (comma-separated)
    - mask_algorithm: STRING
    - table_ddl: STRING
    - view_ddl: STRING
    - is_active: BOOLEAN (no default, must be set from UI)
    
    Raises:
        Exception: If table creation fails
    """
    full_table_name = f"{settings.databricks_catalog}.{settings.databricks_schema}.{settings.databricks_config_table}"
    
    create_table_sql = f"""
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
    
    execute_sql(create_table_sql)


def save_config(config: TableConfig) -> int:
    """Save a new configuration to the Delta table.
    
    Args:
        config: TableConfig to save
    
    Returns:
        ID of the newly created configuration
    
    Raises:
        Exception: If save operation fails
    """
    full_table_name = f"{settings.databricks_catalog}.{settings.databricks_schema}.{settings.databricks_config_table}"
    
    # Convert mask_columns list to comma-separated string
    mask_columns_str = ','.join(config.mask_columns) if config.mask_columns else ''
    
    # Escape single quotes in SQL strings
    def escape_sql(value: Optional[str]) -> str:
        if value is None:
            return 'NULL'
        return f"'{value.replace(chr(39), chr(39) + chr(39))}'"
    
    insert_sql = f"""
    INSERT INTO {full_table_name} 
    (source_table, target_table, target_view, filter_column, lookback_days, use_limit, limit_rows,
     use_custom_filter, custom_filter, mask_columns, mask_algorithm, table_ddl, view_ddl, 
     is_active, created_at, updated_at)
    VALUES (
        {escape_sql(config.source_table)},
        {escape_sql(config.target_table)},
        {escape_sql(config.target_view)},
        {escape_sql(config.filter_column)},
        {config.lookback_days if config.lookback_days else 'NULL'},
        {str(config.use_limit).upper()},
        {config.limit_rows if config.limit_rows else 'NULL'},
        {str(config.use_custom_filter).upper()},
        {escape_sql(config.custom_filter)},
        {escape_sql(mask_columns_str)},
        {escape_sql(config.mask_algorithm)},
        {escape_sql(config.table_ddl)},
        {escape_sql(config.view_ddl)},
        {str(config.is_active).upper()},
        CURRENT_TIMESTAMP(),
        CURRENT_TIMESTAMP()
    )
    """
    
    execute_sql(insert_sql)
    
    # Get the ID of the inserted row
    select_id_sql = f"""
    SELECT id FROM {full_table_name}
    WHERE source_table = {escape_sql(config.source_table)}
      AND target_table = {escape_sql(config.target_table)}
    ORDER BY created_at DESC
    LIMIT 1
    """
    
    result = execute_sql(select_id_sql)
    if result and len(result) > 0:
        return int(result[0]['id'])
    
    raise Exception("Failed to retrieve config ID after insert")


def get_all_configs() -> List[TableConfig]:
    """Retrieve all configurations from the Delta table.
    
    Returns:
        List of TableConfig objects
    
    Raises:
        Exception: If retrieval fails
    """
    full_table_name = f"{settings.databricks_catalog}.{settings.databricks_schema}.{settings.databricks_config_table}"
    
    select_sql = f"""
    SELECT id, source_table, target_table, target_view, filter_column, lookback_days,
           use_limit, limit_rows, use_custom_filter, custom_filter,
           mask_columns, mask_algorithm, table_ddl, view_ddl, is_active
    FROM {full_table_name}
    ORDER BY created_at DESC
    """
    
    try:
        results = execute_sql(select_sql)
    except Exception:
        # Table might not exist yet
        return []
    
    configs: List[TableConfig] = []
    for row in results:
        # Parse mask_columns from comma-separated string to list
        mask_columns_str = row.get('mask_columns', '')
        mask_columns = [col.strip() for col in mask_columns_str.split(',') if col.strip()] if mask_columns_str else []
        
        # Properly convert is_active to boolean
        is_active_value = row.get('is_active')
        if isinstance(is_active_value, bool):
            is_active = is_active_value
        elif isinstance(is_active_value, str):
            is_active = is_active_value.lower() in ('true', '1', 'yes')
        else:
            is_active = bool(is_active_value)
        
        config = TableConfig(
            id=int(row['id']),
            source_table=str(row['source_table']),
            target_table=str(row['target_table']),
            target_view=str(row['target_view']) if row.get('target_view') else None,
            filter_column=str(row['filter_column']) if row.get('filter_column') else None,
            lookback_days=int(row['lookback_days']) if row.get('lookback_days') else None,
            use_limit=bool(row.get('use_limit', False)),
            limit_rows=int(row['limit_rows']) if row.get('limit_rows') else None,
            use_custom_filter=bool(row.get('use_custom_filter', False)),
            custom_filter=str(row['custom_filter']) if row.get('custom_filter') else None,
            mask_columns=mask_columns,
            mask_algorithm=str(row['mask_algorithm']),
            table_ddl=str(row['table_ddl']) if row.get('table_ddl') else None,
            view_ddl=str(row['view_ddl']) if row.get('view_ddl') else None,
            is_active=is_active
        )
        configs.append(config)
    
    return configs


def get_active_configs() -> List[TableConfig]:
    """Retrieve only active configurations.
    
    Returns:
        List of active TableConfig objects
    """
    all_configs = get_all_configs()
    return [config for config in all_configs if config.is_active]


def update_config_status(config_id: int, is_active: bool) -> None:
    """Update the active status of a configuration.
    
    Args:
        config_id: ID of the configuration to update
        is_active: New active status
    
    Raises:
        Exception: If update fails
    """
    full_table_name = f"{settings.databricks_catalog}.{settings.databricks_schema}.{settings.databricks_config_table}"
    
    update_sql = f"""
    UPDATE {full_table_name}
    SET is_active = {str(is_active).upper()},
        updated_at = CURRENT_TIMESTAMP()
    WHERE id = {config_id}
    """
    
    execute_sql(update_sql)


def delete_config(config_id: int) -> None:
    """Delete a configuration.
    
    Args:
        config_id: ID of the configuration to delete
    
    Raises:
        Exception: If delete fails
    """
    full_table_name = f"{settings.databricks_catalog}.{settings.databricks_schema}.{settings.databricks_config_table}"
    
    delete_sql = f"""
    DELETE FROM {full_table_name}
    WHERE id = {config_id}
    """
    
    execute_sql(delete_sql)

