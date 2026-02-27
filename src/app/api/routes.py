"""API routes for Secure Data Movement.

This module defines all REST API endpoints for the SDM web application.
"""

from datetime import datetime
from typing import List

from fastapi import APIRouter, HTTPException, Query

from ...sdm.config import settings
from ...sdm.config_service import (
    get_active_configs,
    get_all_configs,
    initialize_config_table,
    save_config,
    update_config_status,
)
from ...sdm.masking import generate_ddl_statements
from ...sdm.models import (
    ColumnInfo,
    ConfigStatusUpdate,
    InitializeRequest,
    OperationLog,
    OperationResponse,
    TableConfig,
    WorkflowStatus,
    WorkflowTriggerRequest,
    WorkflowTriggerResponse,
)
from ...sdm.table_service import (
    get_table_columns,
    list_catalogs,
    list_schemas,
    list_tables,
)
from ...sdm.workflow_service import get_workflow_status, trigger_workflow

router = APIRouter()


def create_log(step: str, status: str, message: str, details: str = None) -> OperationLog:
    """Create a timestamped operation log entry.
    
    Args:
        step: Operation step name
        status: Status (started, completed, failed)
        message: Log message
        details: Optional detailed information
    
    Returns:
        OperationLog instance
    """
    return OperationLog(
        timestamp=datetime.utcnow().isoformat() + "Z",
        step=step,
        status=status,
        message=message,
        details=details
    )


@router.get("/catalogs", response_model=List[str])
async def get_catalogs() -> List[str]:
    """List all accessible catalogs.
    
    Returns:
        List of catalog names
    
    Raises:
        HTTPException: If catalogs cannot be listed
    """
    try:
        catalogs = list_catalogs()
        return catalogs
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/schemas", response_model=List[str])
async def get_schemas(
    catalog: str = Query(..., description="Catalog name")
) -> List[str]:
    """List all schemas in a catalog.
    
    Args:
        catalog: Catalog name
    
    Returns:
        List of schema names
    
    Raises:
        HTTPException: If schemas cannot be listed
    """
    try:
        schemas = list_schemas(catalog)
        return schemas
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/tables", response_model=List[str])
async def get_tables(
    catalog: str = Query(default=None, description="Catalog name"),
    schema: str = Query(default=None, description="Schema name")
) -> List[str]:
    """List all tables in a catalog and schema.
    
    Args:
        catalog: Catalog name (uses settings default if not provided)
        schema: Schema name (uses settings default if not provided)
    
    Returns:
        List of table names
    
    Raises:
        HTTPException: If tables cannot be listed
    """
    try:
        catalog = catalog or settings.databricks_catalog
        schema = schema or settings.databricks_schema
        
        tables = list_tables(catalog, schema)
        return tables
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/columns/{full_table_name}", response_model=OperationResponse)
async def get_columns(full_table_name: str) -> OperationResponse:
    """Get columns from a table with AI-based PII detection.
    
    Args:
        full_table_name: Fully qualified table name (catalog.schema.table)
    
    Returns:
        OperationResponse with columns data and detailed logs
    
    Raises:
        HTTPException: If columns cannot be retrieved
    """
    logs: List[OperationLog] = []
    
    try:
        # Step 1: Validate table name
        logs.append(create_log(
            "validation",
            "started",
            f"Validating table name: {full_table_name}"
        ))
        
        parts = full_table_name.split('.')
        if len(parts) != 3:
            logs.append(create_log(
                "validation",
                "failed",
                "Invalid table name format",
                f"Expected format: catalog.schema.table, got: {full_table_name}"
            ))
            raise ValueError(
                "Invalid table name format. Expected: catalog.schema.table"
            )
        
        catalog, schema, table = parts
        logs.append(create_log(
            "validation",
            "completed",
            f"Table name validated: {catalog}.{schema}.{table}"
        ))
        
        # Step 2: Fetch table metadata
        logs.append(create_log(
            "fetch_metadata",
            "started",
            "Fetching table schema and column metadata from Unity Catalog"
        ))
        
        columns = get_table_columns(full_table_name, include_ai_detection=False)
        
        logs.append(create_log(
            "fetch_metadata",
            "completed",
            f"Retrieved {len(columns)} columns from table"
        ))
        
        # Step 3: AI PII Detection
        logs.append(create_log(
            "ai_detection",
            "started",
            "Running AI-based PII detection using DSPy Foundation Model"
        ))
        
        columns = get_table_columns(full_table_name, include_ai_detection=True)
        sensitive_count = sum(1 for col in columns if col.is_sensitive)
        
        logs.append(create_log(
            "ai_detection",
            "completed",
            f"PII detection complete: {sensitive_count} sensitive columns identified out of {len(columns)} total"
        ))
        
        # Success
        return OperationResponse(
            success=True,
            message=f"Successfully analyzed {len(columns)} columns ({sensitive_count} sensitive)",
            logs=logs,
            data={
                "columns": [col.dict() for col in columns],
                "total_columns": len(columns),
                "sensitive_columns": sensitive_count,
                "non_sensitive_columns": len(columns) - sensitive_count
            }
        )
    
    except Exception as e:
        logs.append(create_log(
            "error",
            "failed",
            f"Failed to analyze columns: {str(e)}",
            str(e)
        ))
        raise HTTPException(
            status_code=500, 
            detail={
                "message": str(e),
                "logs": [log.dict() for log in logs]
            }
        )


@router.post("/initialize", response_model=OperationResponse)
async def initialize_configuration(request: InitializeRequest) -> OperationResponse:
    """Initialize a new data movement configuration.
    
    This endpoint:
    1. Creates a TableConfig from the request
    2. Generates CTAS and VIEW DDL statements
    3. Saves the configuration to the Delta table
    
    Args:
        request: InitializeRequest with configuration details
    
    Returns:
        OperationResponse with config details and detailed logs
    
    Raises:
        HTTPException: If initialization fails
    """
    logs: List[OperationLog] = []
    
    try:
        # Step 1: Validate configuration table
        logs.append(create_log(
            "config_table",
            "started",
            "Checking if configuration table exists"
        ))
        
        initialize_config_table()
        
        logs.append(create_log(
            "config_table",
            "completed",
            f"Configuration table ready: {settings.databricks_catalog}.{settings.databricks_schema}.{settings.databricks_config_table}"
        ))
        
        # Step 2: Create configuration object
        logs.append(create_log(
            "create_config",
            "started",
            f"Creating configuration for {request.source_table} -> {request.target_table}"
        ))
        
        config = TableConfig(
            source_table=request.source_table,
            target_table=request.target_table,
            target_view=request.target_view,
            filter_column=request.filter_column,
            lookback_days=request.lookback_days,
            use_limit=request.use_limit,
            limit_rows=request.limit_rows,
            use_custom_filter=request.use_custom_filter,
            custom_filter=request.custom_filter,
            mask_columns=request.mask_columns,
            mask_algorithm=request.mask_algorithm,
            is_active=request.is_active
        )
        
        logs.append(create_log(
            "create_config",
            "completed",
            f"Configuration created with {len(request.mask_columns)} columns to mask using {request.mask_algorithm} algorithm"
        ))
        
        # Step 3: Generate DDL statements
        logs.append(create_log(
            "generate_ddl",
            "started",
            "Generating CREATE TABLE AS SELECT (CTAS) statement with masking logic"
        ))
        
        config = generate_ddl_statements(config, secret_value=None)
        
        logs.append(create_log(
            "generate_ddl",
            "completed",
            f"Generated DDL statements (Table DDL: {len(config.table_ddl or '')} chars" + 
            (f", View DDL: {len(config.view_ddl or '')} chars)" if config.view_ddl else ")"),
            details=f"Table DDL:\n{config.table_ddl}\n\n" + 
                    (f"View DDL:\n{config.view_ddl}" if config.view_ddl else "")
        ))
        
        # Step 4: Save to Delta table
        logs.append(create_log(
            "save_config",
            "started",
            "Saving configuration to Delta table"
        ))
        
        config_id = save_config(config)
        
        logs.append(create_log(
            "save_config",
            "completed",
            f"Configuration saved successfully with ID: {config_id}"
        ))
        
        # Success
        return OperationResponse(
            success=True,
            message=f"Configuration initialized successfully for {request.source_table} -> {request.target_table}",
            logs=logs,
            data={
                "config_id": config_id,
                "source_table": request.source_table,
                "target_table": request.target_table,
                "target_view": request.target_view,
                "mask_columns": request.mask_columns,
                "mask_algorithm": request.mask_algorithm,
                "table_ddl": config.table_ddl,
                "view_ddl": config.view_ddl
            }
        )
    
    except Exception as e:
        logs.append(create_log(
            "error",
            "failed",
            f"Failed to initialize configuration: {str(e)}",
            str(e)
        ))
        raise HTTPException(
            status_code=500,
            detail={
                "message": str(e),
                "logs": [log.dict() for log in logs]
            }
        )


@router.get("/configs", response_model=List[TableConfig])
async def get_configurations() -> List[TableConfig]:
    """Get all data movement configurations.
    
    Returns:
        List of TableConfig objects
    
    Raises:
        HTTPException: If configurations cannot be retrieved
    """
    try:
        configs = get_all_configs()
        return configs
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/configs/active")
async def get_active_configurations() -> List[TableConfig]:
    """Get only active configurations.
    
    Returns:
        List of active TableConfig objects
    
    Raises:
        HTTPException: If configuration retrieval fails
    """
    try:
        configs = get_active_configs()
        return configs
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/configs/paginated")
async def get_configurations_paginated(
    page: int = 1,
    page_size: int = 100,
    search: str = ""
) -> dict:
    """Get configurations with pagination and search.
    
    Args:
        page: Page number (1-indexed)
        page_size: Number of items per page
        search: Search query for filtering
    
    Returns:
        Dict with configs, total_count, page, and total_pages
    
    Raises:
        HTTPException: If configuration retrieval fails
    """
    try:
        from src.sdm.config_service import execute_sql
        from src.sdm.config import settings
        
        full_table_name = f"{settings.databricks_catalog}.{settings.databricks_schema}.{settings.databricks_config_table}"
        
        # Build search condition
        search_condition = ""
        if search:
            search_pattern = f"%{search}%"
            search_condition = f"""
            WHERE source_table LIKE '{search_pattern}'
               OR target_table LIKE '{search_pattern}'
               OR COALESCE(target_view, '') LIKE '{search_pattern}'
            """
        
        # Get total count
        count_sql = f"""
        SELECT COUNT(*) as total
        FROM {full_table_name}
        {search_condition}
        """
        count_result = execute_sql(count_sql)
        total_count = int(count_result[0]['total']) if count_result else 0
        
        # Calculate pagination
        total_pages = (total_count + page_size - 1) // page_size
        offset = (page - 1) * page_size
        
        # Get paginated data
        select_sql = f"""
        SELECT id, source_table, target_table, target_view, filter_column, lookback_days,
               use_limit, limit_rows, use_custom_filter, custom_filter,
               mask_columns, mask_algorithm, table_ddl, view_ddl, is_active
        FROM {full_table_name}
        {search_condition}
        ORDER BY created_at DESC
        LIMIT {page_size} OFFSET {offset}
        """
        
        results = execute_sql(select_sql)
        
        # Parse results into TableConfig objects
        configs = []
        for row in results:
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
        
        return {
            "configs": configs,
            "total_count": total_count,
            "page": page,
            "total_pages": total_pages,
            "page_size": page_size
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.patch("/configs/{config_id}/status", response_model=dict)
async def update_configuration_status(
    config_id: int,
    status_update: ConfigStatusUpdate
) -> dict:
    """Update the active status of a configuration.
    
    Args:
        config_id: ID of the configuration to update
        status_update: ConfigStatusUpdate with new status
    
    Returns:
        Dictionary with success message
    
    Raises:
        HTTPException: If update fails
    """
    try:
        update_config_status(config_id, status_update.is_active)
        
        return {
            "message": f"Configuration {config_id} status updated to {'active' if status_update.is_active else 'inactive'}",
            "config_id": config_id,
            "is_active": status_update.is_active
        }
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/configs/{config_id}")
async def update_configuration(
    config_id: int,
    update_data: dict
) -> dict:
    """Update a configuration's fields.
    
    This endpoint allows updating target table, target view, masking algorithm,
    and filter options. Masked columns cannot be updated via this endpoint.
    
    Args:
        config_id: ID of the configuration to update
        update_data: Dictionary with fields to update
    
    Returns:
        Dictionary with success message
    
    Raises:
        HTTPException: If update fails
    """
    try:
        from ...sdm.config_service import execute_sql
        
        full_table_name = f"{settings.databricks_catalog}.{settings.databricks_schema}.{settings.databricks_config_table}"
        
        # Build UPDATE SET clause from provided fields
        set_clauses = []
        
        if 'target_table' in update_data:
            set_clauses.append(f"target_table = '{update_data['target_table']}'")
        
        if 'target_view' in update_data:
            value = f"'{update_data['target_view']}'" if update_data['target_view'] else 'NULL'
            set_clauses.append(f"target_view = {value}")
        
        if 'mask_algorithm' in update_data:
            set_clauses.append(f"mask_algorithm = '{update_data['mask_algorithm']}'")
        
        if 'filter_column' in update_data:
            value = f"'{update_data['filter_column']}'" if update_data['filter_column'] else 'NULL'
            set_clauses.append(f"filter_column = {value}")
        
        if 'lookback_days' in update_data:
            value = str(update_data['lookback_days']) if update_data['lookback_days'] else 'NULL'
            set_clauses.append(f"lookback_days = {value}")
        
        if 'use_limit' in update_data:
            set_clauses.append(f"use_limit = {str(update_data['use_limit']).upper()}")
        
        if 'limit_rows' in update_data:
            value = str(update_data['limit_rows']) if update_data['limit_rows'] else 'NULL'
            set_clauses.append(f"limit_rows = {value}")
        
        if 'use_custom_filter' in update_data:
            set_clauses.append(f"use_custom_filter = {str(update_data['use_custom_filter']).upper()}")
        
        if 'custom_filter' in update_data:
            value = f"'{update_data['custom_filter'].replace(chr(39), chr(39) + chr(39))}'" if update_data['custom_filter'] else 'NULL'
            set_clauses.append(f"custom_filter = {value}")
        
        # Always update updated_at
        set_clauses.append("updated_at = CURRENT_TIMESTAMP()")
        
        if not set_clauses:
            return {"message": "No fields to update"}
        
        update_sql = f"""
        UPDATE {full_table_name}
        SET {', '.join(set_clauses)}
        WHERE id = {config_id}
        """
        
        execute_sql(update_sql)
        
        # Regenerate DDL based on updated configuration
        # Get the updated configuration
        select_sql = f"""
        SELECT source_table, target_table, target_view, filter_column, lookback_days,
               use_limit, limit_rows, use_custom_filter, custom_filter,
               mask_columns, mask_algorithm
        FROM {full_table_name}
        WHERE id = {config_id}
        """
        
        result = execute_sql(select_sql)
        if result and len(result) > 0:
            row = result[0]
            
            # Recreate TableConfig and regenerate DDL
            mask_columns_str = row.get('mask_columns', '')
            mask_columns = [col.strip() for col in mask_columns_str.split(',') if col.strip()] if mask_columns_str else []
            
            config = TableConfig(
                id=config_id,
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
                mask_algorithm=str(row['mask_algorithm'])
            )
            
            # Generate new DDL
            config = generate_ddl_statements(config, secret_value=None)
            
            # Update DDL in database
            def escape_sql(value):
                if value is None:
                    return 'NULL'
                return f"'{value.replace(chr(39), chr(39) + chr(39))}'"
            
            ddl_update_sql = f"""
            UPDATE {full_table_name}
            SET table_ddl = {escape_sql(config.table_ddl)},
                view_ddl = {escape_sql(config.view_ddl)}
            WHERE id = {config_id}
            """
            
            execute_sql(ddl_update_sql)
        
        return {
            "message": f"Configuration {config_id} updated successfully",
            "config_id": config_id
        }
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/settings")
async def get_settings() -> dict:
    """Get application settings.
    
    Returns:
        Dictionary with catalog, schema, config_table, and other settings
    
    Raises:
        HTTPException: If settings cannot be retrieved
    """
    try:
        return {
            "catalog": settings.databricks_catalog,
            "schema": settings.databricks_schema,
            "config_table": settings.databricks_config_table,
            "workflow_id": settings.databricks_workflow_id,
        }
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/workflow/info")
async def get_workflow_info() -> dict:
    """Get information about the configured workflow.
    
    Returns:
        Dictionary with workflow_id, workflow_url, and configuration details
    
    Raises:
        HTTPException: If workflow info cannot be retrieved
    """
    try:
        workflow_id = settings.databricks_workflow_id
        databricks_host = settings.databricks_host
        
        if not workflow_id:
            return {
                "workflow_id": "Not configured",
                "workflow_url": None,
                "message": "Workflow ID is not configured in settings"
            }
        
        # Construct the workflow URL
        workflow_url = None
        if databricks_host and workflow_id:
            # Remove trailing slash from host if present
            host = databricks_host.rstrip('/')
            workflow_url = f"{host}/#job/{workflow_id}"
        
        return {
            "workflow_id": workflow_id,
            "workflow_url": workflow_url,
            "databricks_host": databricks_host,
            "message": "Workflow is configured and ready to run"
        }
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/run", response_model=WorkflowTriggerResponse)
async def trigger_data_movement_workflow(
    request: WorkflowTriggerRequest
) -> WorkflowTriggerResponse:
    """Trigger the Databricks workflow for data movement.
    
    This endpoint triggers the configured Databricks workflow that will
    execute all active configurations based on the provided parameters.
    
    Args:
        request: WorkflowTriggerRequest with config_table and execution_type
    
    Returns:
        WorkflowTriggerResponse with run_id, workflow_url, and message
    
    Raises:
        HTTPException: If workflow trigger fails
    """
    try:
        # Prepare job parameters (new approach for jobs with job parameters configured)
        job_params = {
            "config_table": request.config_table,
            "execution_type": request.execution_type
        }
        
        # Trigger the workflow with job parameters
        run_id = trigger_workflow(job_params=job_params)
        
        # Construct workflow run URL
        workflow_id = settings.databricks_workflow_id
        databricks_host = settings.databricks_host
        workflow_url = None
        
        if databricks_host and run_id:
            # Remove trailing slash from host if present
            host = databricks_host.rstrip('/')
            workflow_url = f"{host}/#job/{workflow_id}/run/{run_id}"
        
        return WorkflowTriggerResponse(
            run_id=run_id,
            workflow_url=workflow_url,
            message=f"Workflow triggered successfully with run_id: {run_id} "
                   f"(config_table: {request.config_table}, execution_type: {request.execution_type})"
        )
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/run/{run_id}/status", response_model=WorkflowStatus)
async def get_run_status(run_id: str) -> WorkflowStatus:
    """Get the status of a running workflow.
    
    Args:
        run_id: Run ID of the workflow
    
    Returns:
        WorkflowStatus with current state and progress
    
    Raises:
        HTTPException: If status cannot be retrieved
    """
    try:
        status = get_workflow_status(run_id)
        return status
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

