#!/bin/bash
# Script to run the Secure Data Movement standalone CLI

echo "Starting Secure Data Movement CLI..."
echo "====================================="
echo ""

# Check if .env file exists
if [ ! -f .env ]; then
    echo "Error: .env file not found."
    echo "Please create .env from .env.example with your Databricks credentials."
    exit 1
fi

echo "Environment configuration found"
echo ""
echo "Executing data movement for all active configurations..."
echo ""

# Run the CLI
uv run python -m src.sdm.cli "$@"

echo ""
echo "Data movement execution completed."
