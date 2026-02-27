#!/bin/bash
# Script to run the Secure Data Movement web application

echo "Starting Secure Data Movement Web Application..."
echo "================================================"
echo ""
echo "Checking environment variables..."

# Check if .env file exists
if [ ! -f .env ]; then
    echo "Warning: .env file not found. Using .env.example as template."
    cp .env.example .env
    echo "Please edit .env with your Databricks credentials before running the application."
    exit 1
fi

echo "Environment configuration found"
echo ""
echo "Starting FastAPI server..."
echo "Access the application at: http://localhost:8000"
echo ""
echo "Press Ctrl+C to stop the server"
echo ""

# Run the application with uvicorn
uv run uvicorn src.app.main:app --reload --host 0.0.0.0 --port 8000
