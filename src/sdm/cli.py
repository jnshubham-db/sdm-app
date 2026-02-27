"""Standalone CLI for running data movement without the web app.

This module provides a command-line interface for executing secure data movement
operations independently of the FastAPI web application.
"""

import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional

from .config import settings
from .config_service import execute_sql, get_active_configs, initialize_config_table
from .models import TableConfig


def execute_config(config: TableConfig) -> tuple[str, str, Optional[str]]:
    """Execute data movement for a single configuration.
    
    Args:
        config: TableConfig to execute
    
    Returns:
        Tuple of (source_table, target_table, error_message)
    """
    try:
        print(f"Processing: {config.source_table} -> {config.target_table}")
        
        # Execute the table DDL
        if config.table_ddl:
            print(f"Executing CTAS: {config.table_ddl[:100]}...")
            execute_sql(config.table_ddl)
            print(f"✓ Created table {config.target_table}")
        
        # Execute the view DDL if present
        if config.view_ddl:
            print(f"Executing VIEW: {config.view_ddl[:100]}...")
            execute_sql(config.view_ddl)
            print(f"✓ Created view {config.target_view}")
        
        print(f"✓ Successfully processed {config.source_table} -> {config.target_table}")
        return (config.source_table, config.target_table, None)
    
    except Exception as e:
        error_msg = str(e)
        print(f"✗ Failed to process {config.source_table} -> {config.target_table}: {error_msg}")
        return (config.source_table, config.target_table, error_msg)


def run_data_movement(
    catalog: Optional[str] = None,
    schema: Optional[str] = None,
    config_table: Optional[str] = None,
    max_threads: Optional[int] = None
) -> dict:
    """Execute data movement for all active configurations.
    
    This function reads all active configurations from the config table and
    executes them in parallel using a thread pool.
    
    Args:
        catalog: Databricks catalog (uses settings default if not specified)
        schema: Databricks schema (uses settings default if not specified)
        config_table: Config table name (uses settings default if not specified)
        max_threads: Maximum concurrent threads (uses settings default if not specified)
    
    Returns:
        Dictionary with execution summary (total, successful, failed)
    """
    # Override settings if parameters provided
    if catalog:
        settings.databricks_catalog = catalog
    if schema:
        settings.databricks_schema = schema
    if config_table:
        settings.databricks_config_table = config_table
    
    print("=" * 80)
    print("SECURE DATA MOVEMENT - CLI Execution")
    print("=" * 80)
    print(f"Catalog: {settings.databricks_catalog}")
    print(f"Schema: {settings.databricks_schema}")
    print(f"Config Table: {settings.databricks_config_table}")
    print("=" * 80)
    
    # Ensure config table exists
    try:
        initialize_config_table()
    except Exception as e:
        print(f"Warning: Could not initialize config table: {e}")
    
    # Get active configurations
    print("\nFetching active configurations...")
    configs = get_active_configs()
    
    if not configs:
        print("No active configurations found.")
        return {
            'total': 0,
            'successful': 0,
            'failed': 0,
            'results': []
        }
    
    print(f"Found {len(configs)} active configuration(s)")
    print()
    
    # Execute configurations in parallel
    max_workers = min(max_threads or settings.max_threads, max(1, len(configs)))
    results = []
    
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(execute_config, config): config for config in configs}
        
        for future in as_completed(futures):
            source_table, target_table, error = future.result()
            results.append({
                'source_table': source_table,
                'target_table': target_table,
                'status': 'SUCCESS' if error is None else 'FAILED',
                'error': error
            })
    
    # Print summary
    print()
    print("=" * 80)
    print("EXECUTION SUMMARY")
    print("=" * 80)
    successful = len([r for r in results if r['status'] == 'SUCCESS'])
    failed = len([r for r in results if r['status'] == 'FAILED'])
    
    print(f"Total configurations: {len(results)}")
    print(f"Successful: {successful}")
    print(f"Failed: {failed}")
    print()
    
    # Print failed configurations
    if failed > 0:
        print("Failed configurations:")
        for result in results:
            if result['status'] == 'FAILED':
                print(f"  - {result['source_table']} -> {result['target_table']}")
                print(f"    Error: {result['error']}")
        print()
    
    print("=" * 80)
    
    return {
        'total': len(results),
        'successful': successful,
        'failed': failed,
        'results': results
    }


def main() -> None:
    """Main entry point for CLI execution.
    
    Usage:
        python -m src.sdm.cli [catalog] [schema] [config_table]
    """
    # Parse command line arguments
    catalog = sys.argv[1] if len(sys.argv) > 1 else None
    schema = sys.argv[2] if len(sys.argv) > 2 else None
    config_table = sys.argv[3] if len(sys.argv) > 3 else None
    
    try:
        result = run_data_movement(catalog, schema, config_table)
        
        # Exit with error code if any failures
        if result['failed'] > 0:
            sys.exit(1)
    
    except Exception as e:
        print(f"\n✗ Fatal error: {e}")
        sys.exit(1)


if __name__ == '__main__':
    main()

