"""Databricks workflow trigger and monitoring service.

This module provides functions for triggering and monitoring Databricks workflows
for data movement operations.
"""

from typing import Optional

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.jobs import RunLifeCycleState, RunResultState

from .config import settings
from .models import WorkflowStatus


def get_workspace_client() -> WorkspaceClient:
    """Get an authenticated Databricks workspace client.
    
    Returns:
        WorkspaceClient instance configured with OAuth credentials
    """
    return WorkspaceClient()


def trigger_workflow(
    workflow_id: Optional[str] = None,
    params: Optional[dict] = None,
    notebook_params: Optional[dict] = None,
    job_params: Optional[dict] = None
) -> str:
    """Trigger a Databricks workflow/job.
    
    Args:
        workflow_id: Job ID to trigger (uses settings default if not specified)
        params: Optional parameters to pass to the workflow (legacy python_params - deprecated)
        notebook_params: Optional notebook parameters (key-value pairs for dbutils.widgets - deprecated)
        job_params: Optional job parameters (recommended - use this for jobs with job parameters configured)
    
    Returns:
        Run ID of the triggered workflow
    
    Raises:
        Exception: If workflow trigger fails or workflow_id is not configured
    """
    job_id = workflow_id or settings.databricks_workflow_id
    
    if not job_id:
        raise Exception(
            "No workflow ID specified. Set DATABRICKS_WORKFLOW_ID in environment "
            "or pass workflow_id parameter"
        )
    
    client = get_workspace_client()
    
    try:
        # Prepare job run arguments
        run_kwargs = {"job_id": int(job_id)}
        
        # Prioritize job_params (new approach) over legacy params
        if job_params:
            # Use job parameters (new approach for jobs with job parameters configured)
            run_kwargs["job_parameters"] = job_params
        elif notebook_params:
            # Add notebook_params if provided (for dbutils.widgets.get - legacy)
            run_kwargs["notebook_params"] = notebook_params
        elif params:
            # Add python_params if provided (legacy support)
            run_kwargs["python_params"] = params
        
        # Trigger the job
        run = client.jobs.run_now(**run_kwargs)
        
        if not run.run_id:
            raise Exception("Failed to get run_id from workflow trigger response")
        
        return str(run.run_id)
    
    except Exception as e:
        raise Exception(f"Failed to trigger workflow {job_id}: {str(e)}")


def get_workflow_status(run_id: str) -> WorkflowStatus:
    """Get the current status of a workflow run.
    
    Args:
        run_id: Run ID of the workflow
    
    Returns:
        WorkflowStatus object with current state and progress
    
    Raises:
        Exception: If status retrieval fails
    """
    client = get_workspace_client()
    
    try:
        # Get run details
        run = client.jobs.get_run(run_id=int(run_id))
        
        # Extract state information
        state = "UNKNOWN"
        progress_percent = 0
        message = ""
        
        if run.state:
            life_cycle_state = run.state.life_cycle_state
            result_state = run.state.result_state
            state_message = run.state.state_message or ""
            
            # Map lifecycle state to our state
            if life_cycle_state == RunLifeCycleState.PENDING:
                state = "PENDING"
                progress_percent = 0
                message = "Workflow is pending execution"
            
            elif life_cycle_state == RunLifeCycleState.RUNNING:
                state = "RUNNING"
                # Estimate progress based on task completion
                progress_percent = _estimate_progress(run)
                message = f"Workflow is running: {state_message}"
            
            elif life_cycle_state == RunLifeCycleState.TERMINATING:
                state = "TERMINATING"
                progress_percent = 95
                message = "Workflow is terminating"
            
            elif life_cycle_state == RunLifeCycleState.TERMINATED:
                # Check result state
                if result_state == RunResultState.SUCCESS:
                    state = "SUCCESS"
                    progress_percent = 100
                    message = "Workflow completed successfully"
                elif result_state == RunResultState.FAILED:
                    state = "FAILED"
                    progress_percent = 0
                    message = f"Workflow failed: {state_message}"
                elif result_state == RunResultState.CANCELED:
                    state = "CANCELED"
                    progress_percent = 0
                    message = "Workflow was canceled"
                elif result_state == RunResultState.TIMEDOUT:
                    state = "TIMEOUT"
                    progress_percent = 0
                    message = "Workflow timed out"
                else:
                    state = "TERMINATED"
                    message = f"Workflow terminated: {state_message}"
            
            elif life_cycle_state == RunLifeCycleState.SKIPPED:
                state = "SKIPPED"
                progress_percent = 0
                message = "Workflow was skipped"
            
            elif life_cycle_state == RunLifeCycleState.INTERNAL_ERROR:
                state = "ERROR"
                progress_percent = 0
                message = f"Internal error: {state_message}"
        
        # Get timestamps
        start_time = run.start_time
        end_time = run.end_time
        
        return WorkflowStatus(
            run_id=run_id,
            state=state,
            progress_percent=progress_percent,
            message=message,
            start_time=start_time,
            end_time=end_time
        )
    
    except Exception as e:
        raise Exception(f"Failed to get workflow status for run {run_id}: {str(e)}")


def _estimate_progress(run) -> int:
    """Estimate workflow progress based on task completion.
    
    Args:
        run: Run object from Databricks SDK
    
    Returns:
        Estimated progress percentage (0-100)
    """
    # Try to estimate progress from tasks
    if run.tasks:
        total_tasks = len(run.tasks)
        completed_tasks = 0
        
        for task in run.tasks:
            if task.state and task.state.life_cycle_state == RunLifeCycleState.TERMINATED:
                if task.state.result_state == RunResultState.SUCCESS:
                    completed_tasks += 1
        
        if total_tasks > 0:
            return min(95, int((completed_tasks / total_tasks) * 100))
    
    # Default progress for running state
    return 50


def wait_for_workflow_completion(
    run_id: str,
    timeout_seconds: int = 3600
) -> WorkflowStatus:
    """Wait for a workflow to complete.
    
    Args:
        run_id: Run ID of the workflow
        timeout_seconds: Maximum time to wait in seconds (default 1 hour)
    
    Returns:
        Final WorkflowStatus
    
    Raises:
        Exception: If timeout is reached or status retrieval fails
    """
    import time
    
    start_time = time.time()
    
    while True:
        status = get_workflow_status(run_id)
        
        # Check if workflow is in terminal state
        if status.state in ['SUCCESS', 'FAILED', 'CANCELED', 'TIMEOUT', 'ERROR', 'SKIPPED']:
            return status
        
        # Check timeout
        if time.time() - start_time > timeout_seconds:
            raise Exception(f"Workflow {run_id} did not complete within {timeout_seconds} seconds")
        
        # Wait before next poll
        time.sleep(5)

