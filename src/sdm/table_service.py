"""Table operations using Databricks SDK.

This module provides functions for interacting with Databricks tables
without using Spark, relying solely on the Databricks SDK.
"""

from typing import List, Optional

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.catalog import TableInfo

from .models import ColumnInfo
from .pii_detector import detect_pii_columns


def get_workspace_client() -> WorkspaceClient:
    """Get an authenticated Databricks workspace client.
    
    Returns:
        WorkspaceClient instance configured with OAuth credentials
    """
    return WorkspaceClient()


def list_catalogs() -> List[str]:
    """List all catalogs accessible to the user.
    
    Returns:
        List of catalog names
    
    Raises:
        Exception: If catalogs cannot be listed
    """
    client = get_workspace_client()
    
    try:
        catalogs = client.catalogs.list()
        catalog_names = []
        
        for catalog in catalogs:
            if catalog.name:
                catalog_names.append(catalog.name)
        
        return sorted(catalog_names)
    
    except Exception as e:
        raise Exception(f"Failed to list catalogs: {str(e)}")


def list_schemas(catalog: str) -> List[str]:
    """List all schemas in a given catalog.
    
    Args:
        catalog: Catalog name
    
    Returns:
        List of schema names
    
    Raises:
        Exception: If schemas cannot be listed
    """
    client = get_workspace_client()
    
    try:
        schemas = client.schemas.list(catalog_name=catalog)
        schema_names = []
        
        for schema in schemas:
            if schema.name:
                schema_names.append(schema.name)
        
        return sorted(schema_names)
    
    except Exception as e:
        raise Exception(f"Failed to list schemas in {catalog}: {str(e)}")


def list_tables(catalog: str, schema: str) -> List[str]:
    """List all tables in a given catalog and schema.
    
    Args:
        catalog: Catalog name
        schema: Schema name
    
    Returns:
        List of table names (without catalog/schema prefix)
    
    Raises:
        Exception: If tables cannot be listed
    """
    client = get_workspace_client()
    
    try:
        # List tables in the schema
        tables = client.tables.list(catalog_name=catalog, schema_name=schema)
        table_names = []
        
        for table in tables:
            if table.name:
                table_names.append(table.name)
        
        return sorted(table_names)
    
    except Exception as e:
        raise Exception(f"Failed to list tables in {catalog}.{schema}: {str(e)}")


def get_table_info(full_table_name: str) -> TableInfo:
    """Get detailed information about a table.
    
    Args:
        full_table_name: Fully qualified table name (catalog.schema.table)
    
    Returns:
        TableInfo object from Databricks SDK
    
    Raises:
        Exception: If table information cannot be retrieved
    """
    client = get_workspace_client()
    
    try:
        return client.tables.get(full_name=full_table_name)
    except Exception as e:
        raise Exception(f"Failed to get table info for {full_table_name}: {str(e)}")


def get_table_columns(full_table_name: str, include_ai_detection: bool = True) -> List[ColumnInfo]:
    """Get columns from a table with optional AI-based PII detection.
    
    Args:
        full_table_name: Fully qualified table name (catalog.schema.table)
        include_ai_detection: Whether to include AI-based PII detection
    
    Returns:
        List of ColumnInfo objects
    
    Raises:
        Exception: If columns cannot be retrieved
    """
    if include_ai_detection:
        # Use AI detection which also fetches column metadata
        parts = full_table_name.split('.')
        if len(parts) != 3:
            raise ValueError(
                f"Invalid table name format: {full_table_name}. "
                "Expected format: catalog.schema.table"
            )
        
        catalog, schema, table = parts
        return detect_pii_columns(catalog, schema, table)
    
    else:
        # Just fetch basic column information without AI
        table_info = get_table_info(full_table_name)
        column_info_list: List[ColumnInfo] = []
        
        if table_info.columns:
            for col in table_info.columns:
                column_info = ColumnInfo(
                    column_name=str(col.name),
                    data_type=str(col.type_text),
                    comment=str(col.comment) if col.comment else None,
                    is_sensitive=False
                )
                column_info_list.append(column_info)
        
        return column_info_list


def find_date_column(full_table_name: str) -> Optional[str]:
    """Find the first date or timestamp column in a table.
    
    This function searches for columns with date/timestamp data types
    to use for filtering operations.
    
    Args:
        full_table_name: Fully qualified table name (catalog.schema.table)
    
    Returns:
        Name of the first date/timestamp column, or None if not found
    
    Raises:
        Exception: If table information cannot be retrieved
    """
    table_info = get_table_info(full_table_name)
    
    if table_info.columns:
        for col in table_info.columns:
            data_type = str(col.type_text).lower()
            if 'date' in data_type or 'timestamp' in data_type:
                return str(col.name)
    
    return None


def get_all_column_names(full_table_name: str) -> List[str]:
    """Get all column names from a table.
    
    Args:
        full_table_name: Fully qualified table name (catalog.schema.table)
    
    Returns:
        List of column names
    
    Raises:
        Exception: If columns cannot be retrieved
    """
    table_info = get_table_info(full_table_name)
    column_names: List[str] = []
    
    if table_info.columns:
        for col in table_info.columns:
            column_names.append(str(col.name))
    
    return column_names

