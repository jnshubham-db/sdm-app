"""FastAPI application for Secure Data Movement.

This module sets up the FastAPI application with CORS, static file serving,
and API routes for the SDM web interface.
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import os

from .api import routes

# Create FastAPI app
app = FastAPI(
    title="Secure Data Movement API",
    description="API for managing secure data movement from Production to QA with PII masking",
    version="1.0.0"
)

# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In production, restrict this to specific origins
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Get the static directory path
static_dir = os.path.join(os.path.dirname(__file__), "static")

# Mount static files
if os.path.exists(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")


@app.get("/")
async def root() -> FileResponse:
    """Serve the main HTML page.
    
    The app binds to 0.0.0.0:8000, which means it's accessible via:
    - http://localhost:8000
    - http://127.0.0.1:8000
    - http://0.0.0.0:8000
    - http://<machine-ip>:8000
    
    All URLs serve the same application. If you see different pages, clear browser cache.
    
    Returns:
        FileResponse serving base.html
    """
    base_path = os.path.join(static_dir, "base.html")
    if os.path.exists(base_path):
        return FileResponse(
            base_path,
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0"
            }
        )
    return FileResponse(
        os.path.join(static_dir, "base.html"),
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0"
        }
    )


@app.get("/health")
async def health_check() -> dict:
    """Health check endpoint.
    
    Returns:
        Dictionary with health status
    """
    return {
        "status": "healthy",
        "service": "Secure Data Movement API",
        "version": "1.0.0"
    }


# Include API routes
app.include_router(routes.router, prefix="/api", tags=["SDM API"])


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)

