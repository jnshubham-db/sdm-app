"""Pydantic models for Secure Data Movement.

This module defines data models for column information, table configurations,
and workflow status tracking.
"""

from typing import List, Optional

from pydantic import BaseModel, Field


class ColumnInfo(BaseModel):
    """Information about a table column including AI-detected sensitivity.
    
    Attributes:
        column_name: Name of the column
        data_type: Data type of the column (e.g., STRING, INT, TIMESTAMP)
        comment: Column comment/description from metadata
        is_sensitive: Whether the column contains PII/sensitive data
        ai_description: AI-generated description of the column purpose
        category: Category of sensitive data (e.g., email, phone, financial)
        reasoning: AI reasoning for sensitivity classification
        confidence: Confidence score (0-100) for sensitivity classification
    """
    
    column_name: str
    data_type: str
    comment: Optional[str] = None
    is_sensitive: bool = False
    ai_description: Optional[str] = None
    category: Optional[str] = None
    reasoning: Optional[str] = None
    confidence: Optional[int] = None


class TableConfig(BaseModel):
    """Configuration for a data movement operation.
    
    Attributes:
        id: Unique configuration ID
        source_table: Fully qualified source table name (catalog.schema.table)
        target_table: Fully qualified target table name
        target_view: Optional view name to create on top of target table
        filter_column: Column to use for filtering (e.g., timestamp column)
        lookback_days: Number of days to look back for filtering
        use_limit: If True, use LIMIT instead of date filtering
        limit_rows: Number of rows to limit (when use_limit is True)
        mask_columns: List of column names to mask
        mask_algorithm: Masking algorithm (hash, partial, aes, full)
        table_ddl: Generated CREATE TABLE AS SELECT statement
        view_ddl: Optional generated CREATE VIEW statement
        is_active: Whether this configuration is active for execution
    """
    
    id: Optional[int] = None
    source_table: str
    target_table: str
    target_view: Optional[str] = None
    filter_column: Optional[str] = None
    lookback_days: Optional[int] = 7
    use_limit: bool = False
    limit_rows: Optional[int] = 1000
    use_custom_filter: bool = False
    custom_filter: Optional[str] = None
    mask_columns: List[str] = Field(default_factory=list)
    mask_algorithm: str = "hash"
    table_ddl: Optional[str] = None
    view_ddl: Optional[str] = None
    is_active: bool = True


class InitializeRequest(BaseModel):
    """Request model for initializing a new configuration.
    
    Attributes:
        source_table: Fully qualified source table name
        target_table: Fully qualified target table name
        target_view: Optional view name
        filter_column: Column to use for filtering
        lookback_days: Number of days to look back
        use_limit: If True, use LIMIT instead of date filtering
        limit_rows: Number of rows to limit (when use_limit is True)
        mask_columns: List of column names to mask
        mask_algorithm: Masking algorithm
        is_active: Whether the configuration is active (default False)
    """
    
    source_table: str
    target_table: str
    target_view: Optional[str] = None
    filter_column: Optional[str] = None
    lookback_days: Optional[int] = 7
    use_limit: bool = False
    limit_rows: Optional[int] = 1000
    use_custom_filter: bool = False
    custom_filter: Optional[str] = None
    mask_columns: List[str]
    mask_algorithm: str
    is_active: bool = False


class ConfigStatusUpdate(BaseModel):
    """Request model for updating configuration status.
    
    Attributes:
        is_active: New active status
    """
    
    is_active: bool


class WorkflowStatus(BaseModel):
    """Status information for a running workflow.
    
    Attributes:
        run_id: Workflow run ID
        state: Current state (PENDING, RUNNING, SUCCESS, FAILED, etc.)
        progress_percent: Estimated progress percentage (0-100)
        message: Status message or error details
        start_time: Workflow start timestamp
        end_time: Workflow end timestamp (if completed)
    """
    
    run_id: str
    state: str
    progress_percent: int = 0
    message: Optional[str] = None
    start_time: Optional[int] = None
    end_time: Optional[int] = None


class WorkflowTriggerRequest(BaseModel):
    """Request model for triggering a workflow.
    
    Attributes:
        config_table: Full config table name (catalog.schema.table)
        execution_type: Type of execution - 'table' or 'view'
    """
    
    config_table: str
    execution_type: str = Field(pattern="^(table|view)$")


class WorkflowTriggerResponse(BaseModel):
    """Response model for triggering a workflow.
    
    Attributes:
        run_id: ID of the triggered workflow run
        workflow_url: URL to the workflow run in Databricks UI
        message: Success or error message
    """
    
    run_id: str
    workflow_url: Optional[str] = None
    message: str


class OperationLog(BaseModel):
    """Log entry for an operation step.
    
    Attributes:
        timestamp: ISO timestamp of the log entry
        step: Name of the operation step
        status: Status (started, completed, failed)
        message: Log message
        details: Optional detailed information (SQL query, error, etc.)
    """
    
    timestamp: str
    step: str
    status: str  # started, completed, failed
    message: str
    details: Optional[str] = None


class OperationResponse(BaseModel):
    """Response model for operations with logging.
    
    Attributes:
        success: Whether the operation succeeded
        message: Summary message
        logs: List of operation logs
        data: Optional data payload
    """
    
    success: bool
    message: str
    logs: List[OperationLog]
    data: Optional[dict] = None

