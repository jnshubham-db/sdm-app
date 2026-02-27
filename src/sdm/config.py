"""Configuration management for Secure Data Movement.

All settings are loaded from environment variables (via .env file for local development).
"""

import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

# Load .env file if it exists (for local development)
_env_path = Path(__file__).parent.parent.parent / ".env"
if _env_path.exists():
    load_dotenv(_env_path)


class Settings:
    """Application settings loaded entirely from environment variables.

    Required env vars:
        DATABRICKS_HOST: Workspace URL
        DATABRICKS_CLIENT_ID: OAuth service principal client ID
        DATABRICKS_CLIENT_SECRET: OAuth service principal client secret
        DATABRICKS_WAREHOUSE_ID: SQL warehouse ID

    Optional env vars (with defaults):
        DATABRICKS_WORKFLOW_ID: Workflow/job ID for data movement
        DATABRICKS_CATALOG: Default catalog name (default: testc1)
        DATABRICKS_SCHEMA: Default schema name (default: demo)
        DATABRICKS_CONFIG_TABLE: Configuration table name (default: sdm_config)
        DSPY_MODEL_NAME: AI model for PII detection (default: databricks/databricks-claude-sonnet-4)
        MAX_THREADS: Maximum concurrent threads (default: 32)
    """

    def __init__(self) -> None:
        """Initialize settings from environment variables."""
        # Databricks authentication
        self.databricks_host: str = os.getenv("DATABRICKS_HOST", "")
        self.databricks_client_id: str = os.getenv("DATABRICKS_CLIENT_ID", "")
        self.databricks_client_secret: str = os.getenv("DATABRICKS_CLIENT_SECRET", "")

        # Databricks resource configuration
        self.databricks_warehouse_id: Optional[str] = os.getenv("DATABRICKS_WAREHOUSE_ID")
        self.databricks_workflow_id: Optional[str] = os.getenv("DATABRICKS_WORKFLOW_ID")
        self.databricks_catalog: str = os.getenv("DATABRICKS_CATALOG", "testc1")
        self.databricks_schema: str = os.getenv("DATABRICKS_SCHEMA", "demo")
        self.databricks_config_table: str = os.getenv("DATABRICKS_CONFIG_TABLE", "sdm_config")

        # AI / PII detection
        self.dspy_model_name: str = os.getenv(
            "DSPY_MODEL_NAME", "databricks/databricks-claude-sonnet-4"
        )

        # Performance
        self.max_threads: int = int(os.getenv("MAX_THREADS", "32"))


# Global settings instance
settings = Settings()
