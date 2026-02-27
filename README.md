# Secure Data Movement (SDM)

Secure Data Movement automates the process of copying Unity Catalog tables between Databricks environments (e.g. Production to QA/Dev) while detecting and masking sensitive data. It combines a FastAPI web application with a CLI installer that provisions all required Databricks resources in a single command.

## How the Application Works

The application runs as a **Databricks App** and follows a three-stage workflow:

### Stage 1 -- Initialize

A user selects a source table from Unity Catalog. The backend fetches column metadata via the Databricks SDK and runs **AI-based PII detection** using DSPy with a Databricks Foundation Model. Each column is classified as sensitive or non-sensitive with a confidence score. The user then configures:

- **Target table / view names** in the destination catalog and schema
- **Masking algorithm** for the detected sensitive columns
- **Data filters** (date-based lookback, row limit, or a custom WHERE clause)

The backend generates a `CREATE OR REPLACE TABLE ... AS SELECT` statement where every sensitive column has a masking expression applied (e.g. `sha2(CAST(email AS STRING), 256) AS email`). The full configuration -- source, target, DDL, filter, masking -- is saved to a Delta config table.

### Stage 2 -- Configure

All saved configurations are displayed in a searchable, paginated list. Users can toggle individual flows active/inactive, edit target tables, masking algorithms, and filter criteria. Changes persist immediately to the Delta config table.

### Stage 3 -- Run

The user triggers a Databricks **workflow** from the UI. The workflow reads all active configurations from the Delta config table and executes the generated DDL statements (table and/or view creation) **in parallel** using a `ThreadPoolExecutor` inside a Databricks notebook. The UI polls the run status and displays a progress bar with results.

### Masking Algorithms

| Algorithm | Description |
|-----------|-------------|
| `hash` | SHA-256 hash of the column value |
| `partial` | Spark `mask()` function (partial character replacement) |
| `aes` | AES-GCM encryption with a secret key from Databricks secret scope |
| `full` | Full replacement of all characters with `*` |

### Data Filtering Options

| Filter | Description |
|--------|-------------|
| Date-based | WHERE clause using a date/timestamp column with lookback days |
| LIMIT | Simple row count limit |
| Custom | Arbitrary WHERE clause (advanced) |

## Architecture

```
                    ┌────────────────────────────────────────┐
                    │          Databricks Workspace           │
                    │                                        │
  sdm install ─────►  ┌──────────┐     ┌──────────────────┐ │
                    │  │ Notebook │     │  Databricks App  │ │
                    │  │ (DDL     │◄────│  (FastAPI +      │ │
                    │  │  runner) │     │   Alpine.js UI)  │ │
                    │  └──────────┘     └────────┬─────────┘ │
                    │       │                    │           │
                    │       ▼                    ▼           │
                    │  ┌──────────┐     ┌──────────────────┐ │
                    │  │ Workflow │     │  Unity Catalog   │ │
                    │  │ (Job)    │     │  (tables, PII    │ │
                    │  └──────────┘     │   detection)     │ │
                    │                   └──────────────────┘ │
                    │                                        │
                    │  ┌──────────────────────────────────┐  │
                    │  │  Delta Config Table (sdm_config) │  │
                    │  └──────────────────────────────────┘  │
                    └────────────────────────────────────────┘
```

## Project Structure

```
clean/
├── pyproject.toml                  # Build config, dependencies, CLI entry point
├── .env.example                    # Environment variable template
├── .python-version                 # Python 3.10
├── run_webapp.sh                   # Start the web app locally
├── run_cli.sh                      # Run CLI data movement locally
├── src/
│   ├── app/                        # FastAPI web application
│   │   ├── main.py                 # App entry point, CORS, static files
│   │   ├── api/
│   │   │   └── routes.py           # REST API endpoints
│   │   └── static/
│   │       ├── base.html           # SPA shell (nav, footer)
│   │       ├── js/app.js           # Alpine.js frontend logic
│   │       └── pages/
│   │           ├── home.html       # Landing page
│   │           ├── initialize.html # Source table + PII analysis + config form
│   │           ├── configure.html  # Config list with toggles and edit modal
│   │           └── run.html        # Workflow trigger + progress tracking
│   └── sdm/                        # Core business logic
│       ├── config.py               # Settings loaded from environment variables
│       ├── models.py               # Pydantic data models
│       ├── config_service.py       # Delta table CRUD for configurations
│       ├── table_service.py        # Unity Catalog metadata operations
│       ├── pii_detector.py         # AI-powered PII column detection (DSPy)
│       ├── masking.py              # SQL generation for masked CTAS / VIEW
│       ├── workflow_service.py     # Databricks job trigger + status polling
│       ├── cli.py                  # Standalone CLI for local data movement
│       ├── install.py              # CLI installer (sdm install / sdm run)
│       └── notebooks/
│           └── execute_ddl_parallel.py  # Notebook for parallel DDL execution
└── tests/
    ├── test_install.py             # Installer CLI tests
    ├── test_config_service.py      # Config CRUD tests
    ├── test_masking.py             # Masking SQL generation tests
    ├── test_pii_detector.py        # PII detection tests
    └── test_table_service.py       # Table metadata tests
```

## Prerequisites

- Python 3.10+
- [uv](https://github.com/astral-sh/uv) (Python package manager)
- A Databricks workspace with:
  - Unity Catalog enabled
  - A SQL Warehouse (must already exist)
  - A Databricks CLI profile configured (e.g. via `databricks auth login`)

## Installation

The `sdm install` command provisions all Databricks resources automatically. No manual setup of workflows, apps, or config tables is needed.

### Quick Start

```bash
cd clean/
uv run sdm install
```

The installer prompts for configuration values (all have sensible defaults except the SQL Warehouse ID):

| Parameter | Default | Description |
|-----------|---------|-------------|
| `--profile` | `DEFAULT` | Databricks CLI profile |
| `--app-name` | `sdm-app` | Name for the Databricks App |
| `--workflow-name` | `sdm-workflow` | Name for the Databricks Job |
| `--warehouse-id` | *(required)* | SQL Warehouse ID |
| `--catalog` | `testc1` | Default Unity Catalog catalog |
| `--schema` | `demo` | Default schema |
| `--config-table` | `sdm_config` | Delta table for configurations |
| `--model-name` | `databricks/databricks-claude-sonnet-4` | Foundation model for PII detection |
| `--workspace-path` | `/Workspace/apps/sdm` | Where notebooks and app code are uploaded |

You can also skip prompts by passing values directly:

```bash
uv run sdm install \
  --warehouse-id abc123def \
  --catalog my_catalog \
  --schema my_schema
```

### What the Installer Does

1. **Connects** to Databricks using the specified CLI profile
2. **Uploads the execution notebook** (`execute_ddl_parallel.py`) to the workspace
3. **Creates a Databricks Job** with a notebook task and parameter definitions (or reuses an existing job with the same name)
4. **Uploads all application source files** (Python, HTML, JS) to the workspace, preserving directory structure
5. **Generates and uploads `app.yaml`** with environment variables pointing to the created job, warehouse, catalog, schema, and AI model
6. **Generates and uploads `requirements.txt`** for the Databricks App runtime
7. **Creates a Databricks App** (or reuses an existing one; if the app is in a fatal state, it is automatically deleted and recreated)
8. **Deploys the App** using snapshot mode
9. **Initialises the config Delta table** via SQL (`CREATE TABLE IF NOT EXISTS`)
10. **Prints a summary** with the app URL, job ID, config table name, and workspace paths

The installer is **idempotent** -- running it again reuses existing resources instead of creating duplicates.

### Building a Wheel

To distribute as a standalone package:

```bash
cd clean/
uv build                          # produces dist/securedatamovement-1.0.0-py3-none-any.whl
uv pip install dist/*.whl         # installs the sdm command globally
sdm install                       # run from anywhere
```

## Local Development

For running the app locally (outside of Databricks Apps), configure environment variables manually:

```bash
cp .env.example .env
```

Edit `.env` with your values:

```
DATABRICKS_HOST=https://your-workspace.cloud.databricks.com
DATABRICKS_CLIENT_ID=your_client_id
DATABRICKS_CLIENT_SECRET=your_client_secret
DATABRICKS_WAREHOUSE_ID=your_warehouse_id
DATABRICKS_WORKFLOW_ID=your_workflow_id
DATABRICKS_CATALOG=testc1
DATABRICKS_SCHEMA=demo
DATABRICKS_CONFIG_TABLE=sdm_config
DSPY_MODEL_NAME=databricks/databricks-claude-sonnet-4
```

### Web Application

```bash
./run_webapp.sh
```

Open [http://localhost:8000](http://localhost:8000). The app provides a step-by-step UI:

- **Home** -- Overview and navigation
- **Initialize** -- Select source table, analyze columns for PII, configure masking, save
- **Configure** -- View/edit/toggle all saved configurations
- **Run** -- Trigger the Databricks workflow and monitor progress

### CLI Data Movement

```bash
uv run sdm run
```

Or with overrides:

```bash
uv run sdm run --catalog my_catalog --schema my_schema --config-table my_config
```

### Running Tests

```bash
uv run pytest tests/ -v
```

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/catalogs` | List Unity Catalog catalogs |
| GET | `/api/schemas?catalog=X` | List schemas in a catalog |
| GET | `/api/tables?catalog=X&schema=Y` | List tables in a schema |
| GET | `/api/columns/{catalog.schema.table}` | Get columns with AI PII detection |
| POST | `/api/initialize` | Save a new config with generated DDL |
| GET | `/api/configs` | Get all configurations |
| GET | `/api/configs/active` | Get active configurations only |
| GET | `/api/configs/paginated` | Paginated config list with search |
| PATCH | `/api/configs/{id}/status` | Toggle active/inactive |
| PUT | `/api/configs/{id}` | Update config fields and regenerate DDL |
| GET | `/api/settings` | Get app settings (catalog, schema, etc.) |
| GET | `/api/workflow/info` | Get workflow ID and URL |
| POST | `/api/run` | Trigger the Databricks workflow |
| GET | `/api/run/{run_id}/status` | Poll workflow run status |

## What the Installer Does NOT Handle

These require manual setup:

- Creating the SQL Warehouse (must pre-exist)
- Granting the app's service principal permissions on Unity Catalog objects (catalogs, schemas, tables)
- Foundation Model endpoint access and permissions
