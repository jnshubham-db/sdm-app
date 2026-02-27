# Databricks notebook source
"""Parallel DDL Execution Notebook.

This Databricks notebook reads configuration from a config table and executes
table/view DDL statements in parallel using concurrent futures.

Expected workflow parameters:
- config_table: Full table name (catalog.schema.table) containing configurations
- execution_type: Either 'table' or 'view' to specify which DDL to execute
"""

# COMMAND ----------

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Dict, List, Optional, Tuple
import logging
import traceback

# COMMAND ----------

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# COMMAND ----------

def get_widget_parameters() -> Tuple[str, str]:
    """Get parameters from workflow widgets.
    
    Returns:
        Tuple of (config_table, execution_type)
    
    Raises:
        Exception: If required parameters are missing
    """
    try:
        config_table = dbutils.widgets.get("config_table")
        execution_type = dbutils.widgets.get("execution_type")
        
        if not config_table:
            raise ValueError("config_table parameter is required")
        
        if not execution_type:
            raise ValueError("execution_type parameter is required")
        
        if execution_type not in ['table', 'view']:
            raise ValueError(f"execution_type must be 'table' or 'view', got: {execution_type}")
        
        logger.info(f"Parameters - config_table: {config_table}, execution_type: {execution_type}")
        return config_table, execution_type
    
    except Exception as e:
        logger.error(f"Error getting widget parameters: {str(e)}")
        raise

# COMMAND ----------

def get_audit_log_table(config_table: str) -> str:
    """Get audit log table name from config table name.
    
    Args:
        config_table: Full config table name (catalog.schema.table)
    
    Returns:
        Audit log table name
    """
    parts = config_table.split('.')
    if len(parts) == 3:
        catalog, schema, table = parts
        return f"{catalog}.{schema}.{table}_audit_log"
    else:
        return f"{config_table}_audit_log"

# COMMAND ----------

def create_audit_log_table(audit_table: str) -> None:
    """Create audit log table if it doesn't exist.
    
    Args:
        audit_table: Full audit table name
    """
    try:
        create_sql = f"""
        CREATE TABLE IF NOT EXISTS {audit_table} (
            audit_id BIGINT GENERATED ALWAYS AS IDENTITY,
            config_id INT,
            execution_type STRING,
            execution_status STRING,
            start_time TIMESTAMP,
            end_time TIMESTAMP,
            duration_seconds DOUBLE,
            error_message STRING,
            ddl_statement STRING,
            created_at TIMESTAMP
        )
        """
        spark.sql(create_sql)
        logger.info(f"Audit log table created/verified: {audit_table}")
    
    except Exception as e:
        logger.error(f"Error creating audit log table: {str(e)}")
        raise

# COMMAND ----------

def log_audit_entry(
    audit_table: str,
    config_id: int,
    execution_type: str,
    status: str,
    start_time: datetime,
    end_time: Optional[datetime] = None,
    error_message: Optional[str] = None,
    ddl_statement: Optional[str] = None
) -> None:
    """Log an audit entry for DDL execution.
    
    Args:
        audit_table: Full audit table name
        config_id: Configuration ID
        execution_type: Type of execution (table/view)
        status: Execution status (SUCCESS/FAILED)
        start_time: Execution start time
        end_time: Execution end time
        error_message: Error message if failed
        ddl_statement: DDL statement executed
    """
    try:
        duration = None
        if end_time:
            duration = (end_time - start_time).total_seconds()
        
        # Escape single quotes in strings
        def escape_sql_string(s: Optional[str]) -> str:
            if s is None:
                return "NULL"
            return f"'{s.replace(chr(39), chr(39) + chr(39))}'"
        
        insert_sql = f"""
        INSERT INTO {audit_table} 
            (config_id, execution_type, execution_status, start_time, end_time, 
             duration_seconds, error_message, ddl_statement, created_at)
        VALUES (
            {config_id},
            '{execution_type}',
            '{status}',
            TIMESTAMP '{start_time.strftime("%Y-%m-%d %H:%M:%S")}',
            {f"TIMESTAMP '{end_time.strftime('%Y-%m-%d %H:%M:%S')}'" if end_time else 'NULL'},
            {duration if duration else 'NULL'},
            {escape_sql_string(error_message)},
            {escape_sql_string(ddl_statement)},
            TIMESTAMP '{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}'
        )
        """
        
        spark.sql(insert_sql)
        logger.info(f"Audit entry logged for config_id: {config_id}, status: {status}")
    
    except Exception as e:
        logger.error(f"Error logging audit entry: {str(e)}")
        # Don't raise - we don't want audit logging to fail the main execution

# COMMAND ----------

def get_active_configurations(config_table: str, execution_type: str) -> List[Dict]:
    """Get active configurations from the config table.
    
    Args:
        config_table: Full config table name
        execution_type: 'table' or 'view'
    
    Returns:
        List of configuration dictionaries
    """
    try:
        # Determine which DDL column to check based on execution_type
        ddl_column = "table_ddl" if execution_type == "table" else "view_ddl"
        
        query = f"""
        SELECT 
            id,
            source_table,
            target_table,
            target_view,
            {ddl_column} as ddl_statement
        FROM {config_table}
        WHERE is_active = TRUE
          AND {ddl_column} IS NOT NULL
          AND TRIM({ddl_column}) != ''
        ORDER BY id
        """
        
        logger.info(f"Fetching active configurations for {execution_type}")
        logger.info(f"Query: {query}")
        
        df = spark.sql(query)
        configs = df.collect()
        
        logger.info(f"Found {len(configs)} active configurations")
        
        return [row.asDict() for row in configs]
    
    except Exception as e:
        logger.error(f"Error fetching configurations: {str(e)}")
        raise

# COMMAND ----------

def execute_ddl(
    config_id: int,
    ddl_statement: str,
    execution_type: str,
    audit_table: str,
    source_table: Optional[str] = None,
    target: Optional[str] = None
) -> Dict:
    """Execute a single DDL statement and log the result.
    
    Args:
        config_id: Configuration ID
        ddl_statement: DDL statement to execute
        execution_type: 'table' or 'view'
        audit_table: Audit log table name
        source_table: Source table name for logging
        target: Target table/view name for logging
    
    Returns:
        Dictionary with execution results
    """
    start_time = datetime.now()
    result = {
        'config_id': config_id,
        'source_table': source_table,
        'target': target,
        'execution_type': execution_type,
        'status': 'FAILED',
        'error': None,
        'start_time': start_time,
        'end_time': None,
        'duration_seconds': None
    }
    
    try:
        logger.info(f"Executing {execution_type} DDL for config_id: {config_id}")
        logger.info(f"Target: {target}")
        logger.debug(f"DDL: {ddl_statement}")
        
        # Execute the DDL
        spark.sql(ddl_statement)
        
        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()
        
        result['status'] = 'SUCCESS'
        result['end_time'] = end_time
        result['duration_seconds'] = duration
        
        logger.info(f"Successfully executed {execution_type} for config_id: {config_id} "
                   f"in {duration:.2f} seconds")
        
        # Log to audit table
        log_audit_entry(
            audit_table=audit_table,
            config_id=config_id,
            execution_type=execution_type,
            status='SUCCESS',
            start_time=start_time,
            end_time=end_time,
            ddl_statement=ddl_statement
        )
    
    except Exception as e:
        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()
        error_message = f"{str(e)}\n{traceback.format_exc()}"
        
        result['error'] = error_message
        result['end_time'] = end_time
        result['duration_seconds'] = duration
        
        logger.error(f"Failed to execute {execution_type} for config_id: {config_id}: {str(e)}")
        logger.error(f"Traceback: {traceback.format_exc()}")
        
        # Log to audit table
        log_audit_entry(
            audit_table=audit_table,
            config_id=config_id,
            execution_type=execution_type,
            status='FAILED',
            start_time=start_time,
            end_time=end_time,
            error_message=error_message,
            ddl_statement=ddl_statement
        )
    
    return result

# COMMAND ----------

def execute_ddl_parallel(
    configurations: List[Dict],
    execution_type: str,
    audit_table: str,
    max_workers: int = 10
) -> Dict:
    """Execute DDL statements in parallel using ThreadPoolExecutor.
    
    Args:
        configurations: List of configuration dictionaries
        execution_type: 'table' or 'view'
        audit_table: Audit log table name
        max_workers: Maximum number of parallel threads
    
    Returns:
        Dictionary with execution summary
    """
    logger.info(f"Starting parallel DDL execution with {max_workers} workers")
    logger.info(f"Total configurations to process: {len(configurations)}")
    
    results = []
    
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        # Submit all tasks
        future_to_config = {
            executor.submit(
                execute_ddl,
                config['id'],
                config['ddl_statement'],
                execution_type,
                audit_table,
                config.get('source_table'),
                config.get('target_view') if execution_type == 'view' else config.get('target_table')
            ): config
            for config in configurations
        }
        
        # Process completed tasks
        for future in as_completed(future_to_config):
            config = future_to_config[future]
            try:
                result = future.result()
                results.append(result)
                
                status_emoji = "✅" if result['status'] == 'SUCCESS' else "❌"
                logger.info(f"{status_emoji} Config ID {result['config_id']}: {result['status']}")
            
            except Exception as e:
                logger.error(f"Unexpected error processing config {config['id']}: {str(e)}")
                results.append({
                    'config_id': config['id'],
                    'status': 'FAILED',
                    'error': str(e)
                })
    
    # Generate summary
    total = len(results)
    successful = sum(1 for r in results if r['status'] == 'SUCCESS')
    failed = total - successful
    
    summary = {
        'total_configs': total,
        'successful': successful,
        'failed': failed,
        'success_rate': (successful / total * 100) if total > 0 else 0,
        'results': results
    }
    
    logger.info("=" * 80)
    logger.info(f"EXECUTION SUMMARY")
    logger.info("=" * 80)
    logger.info(f"Total Configurations: {total}")
    logger.info(f"Successful: {successful}")
    logger.info(f"Failed: {failed}")
    logger.info(f"Success Rate: {summary['success_rate']:.2f}%")
    logger.info("=" * 80)
    
    return summary

# COMMAND ----------

def main() -> None:
    """Main execution function."""
    overall_start = datetime.now()
    
    try:
        logger.info("=" * 80)
        logger.info("STARTING PARALLEL DDL EXECUTION")
        logger.info("=" * 80)
        
        # Get parameters
        config_table, execution_type = get_widget_parameters()
        
        # Get audit table name
        audit_table = get_audit_log_table(config_table)
        logger.info(f"Audit log table: {audit_table}")
        
        # Create audit table if needed
        create_audit_log_table(audit_table)
        
        # Get active configurations
        configurations = get_active_configurations(config_table, execution_type)
        
        if not configurations:
            logger.warning(f"No active configurations found for {execution_type}")
            logger.info("EXECUTION COMPLETED - Nothing to process")
            return
        
        # Execute in parallel
        summary = execute_ddl_parallel(
            configurations=configurations,
            execution_type=execution_type,
            audit_table=audit_table,
            max_workers=10
        )
        
        # Calculate total duration
        overall_end = datetime.now()
        total_duration = (overall_end - overall_start).total_seconds()
        
        logger.info("=" * 80)
        logger.info(f"TOTAL EXECUTION TIME: {total_duration:.2f} seconds")
        logger.info("=" * 80)
        
        # Display failed configurations if any
        if summary['failed'] > 0:
            logger.warning("FAILED CONFIGURATIONS:")
            for result in summary['results']:
                if result['status'] == 'FAILED':
                    logger.error(f"  Config ID {result['config_id']}: {result.get('error', 'Unknown error')}")
        
        logger.info("EXECUTION COMPLETED SUCCESSFULLY")
    
    except Exception as e:
        logger.error(f"FATAL ERROR: {str(e)}")
        logger.error(traceback.format_exc())
        raise

# COMMAND ----------

# Execute main function
if __name__ == "__main__":
    main()

