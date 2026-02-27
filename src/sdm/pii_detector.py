"""PII detection using DSPy and AI classification.

This module provides AI-powered PII/sensitive data detection for table columns
using DSPy and Databricks Foundation Models.
"""

from typing import List

import dspy
from databricks.sdk import WorkspaceClient

from .config import settings
from .models import ColumnInfo

class ColumnLabel(dspy.Signature):
    """DSPy signature for labeling individual columns (metadata-driven only).

    Task:
        Analyze a single column’s metadata (table name, column name, declared data type, and comment)
        and classify it based on sensitivity, inferred semantics, and masking requirement within a TELECOM domain.

    Objective:
        - Identify columns that contain personally identifiable or highly sensitive data.
        - Limit masking to only those columns that represent genuine privacy or regulatory risk.
        - Infer correct data semantics (phone number, device ID, etc.) and likely true data type
          purely from metadata patterns (name, type, description).

    Domain Context:
        The dataset belongs to the TELECOM domain and may include subscriber, device, and network data.
        Columns may represent fields like MSISDN, IMEI, IMSI, ICCID, SIM, customer_name, or billing info.

    Classification Logic:
        1. **PII vs Non-PII**
           - "Mask" → Column directly identifies a person (PII) or exposes confidential data (Sensitive).
           - "No Mask" → Operational, technical, or anonymized columns.

        2. **Inference from Metadata (no data samples available):**
           Use name, comment, and declared data type patterns:
           - If declared type is STRING but column name implies numeric content
             (e.g., imei, imsi, msisdn, iccid), infer as “NUMERIC-LIKE”.
           - If name/comment suggests a date, code, or boolean flag, infer accordingly.
           - Detect numeric identifiers embedded in strings, e.g., “subscriber_number”, “device_id”.

        3. **Phone Number Detection:**
           Mark `is_phone_number = 'Y'` when column name/comment includes
           msisdn, mdn, dn, mobile, phone, subscriber_number, contact_number, etc.
           Include other telecom variants that imply subscriber dialable identifiers.

        4. **Category and Label Rules:**
           - Category: phone, email, ID, name, address, auth, device, financial, or other.
           - Label: “PII”, “Sensitive”, or “Non-sensitive”.
           - Classification: “mask” if label is PII or Sensitive, otherwise “no mask”.

        5. **Confidence Scoring (0–100):**
           - 90–100 → clear and direct match (e.g., column name = msisdn, email)
           - 70–89 → strong but indirect (e.g., contact_number, subscriber_number)
           - 50–69 → weak signal or partial match
           - <50 → default / fallback, likely non-sensitive

        6. **Reasoning (1-line):**
           Summarize the rationale, e.g.:
           - “Column name contains ‘msisdn’, a telecom subscriber number — mask required.”
           - “Appears to be internal service identifier — non-personal, no mask needed.”
           - “Name suggests IMEI — device-specific but not directly personal, mark Sensitive.”

    Outputs (all metadata-driven, no raw data inspection):
        - column_name: Original name of the column.
        - inferred_data_type: Best-guess actual data type from metadata pattern.
        - is_phone_number: 'Y' or 'N' indicating if this column refers to a phone number.
        - classification: 'mask' or 'no mask' decision.
        - reasoning: One-line explanation of classification rationale.

    Attributes:
        Inputs:
            table_name: Table name.
            column_name: Column name.
            data_type: Declared data type of the column.
            comment: Optional column description or remark.

        Outputs:
            column_name: Echo of the column name.
            inferred_data_type: Corrected/inferred data type (based on metadata).
            is_phone_number: 'Y' if phone-related; else 'N'.
            classification: 'mask' / 'no mask' decision.
            reasoning: One-liner explaining rationale.
    """

    # Inputs
    table_name: str = dspy.InputField(desc="Table name")
    column_name: str = dspy.InputField(desc="Column name")
    data_type: str = dspy.InputField(desc="Declared data type of the column (e.g., STRING, INT)")
    comment: str = dspy.InputField(desc="Column comment/description, if available")

    # Outputs
    column_name_out: str = dspy.OutputField(desc="Column name (echoed from input)")
    inferred_data_type: str = dspy.OutputField(desc="Best-guess actual data type inferred from metadata")
    is_phone_number: str = dspy.OutputField(desc="'Y' if phone-related column, else 'N'")
    classification: str = dspy.OutputField(desc="'mask' if column is PII/Sensitive, else 'no mask'")
    reasoning: str = dspy.OutputField(desc="One-line reasoning summary for classification")


class PIILabeler(dspy.Signature):
    """DSPy signature for batch PII labeling (metadata-only).

    Task:
        Given a list of column metadata, analyze each entry using `ColumnLabel` rules
        to classify which columns should be masked in internal QA/test environments.

    Objective:
        - Identify only the most privacy-sensitive or regulated columns.
        - Exclude IDs, technical metrics, and operational data that pose low risk.
        - Adapt to TELECOM-specific identifiers (MSISDN, IMEI, IMSI, ICCID, etc.).

    Output:
        List of `ColumnLabel` results including:
        - column_name
        - inferred_data_type
        - is_phone_number
        - classification
        - reasoning
    """

    inputs: List[ColumnLabel] = dspy.InputField(
        desc="List of column metadata (table_name, column_name, data_type, comment)"
    )
    results: List[ColumnLabel] = dspy.OutputField(
        desc="List of labeled columns with inferred data type, phone number detection, mask decision, and reasoning"
    )



_dspy_initialized = False


def initialize_dspy() -> None:
    """Initialize DSPy with the configured language model.
    
    This function configures DSPy to use the Databricks Foundation Model
    specified in the settings. It only initializes once to avoid async context issues.
    """
    global _dspy_initialized
    if not _dspy_initialized:
        lm = dspy.LM(settings.dspy_model_name)
        dspy.configure(lm=lm)
        _dspy_initialized = True


def detect_pii_columns(
    table_catalog: str,
    table_schema: str,
    table_name: str
) -> List[ColumnInfo]:
    """Detect PII columns in a table using AI classification.
    
    This function fetches table metadata from Databricks, uses DSPy to classify
    each column's sensitivity, and returns detailed column information including
    AI-generated descriptions and sensitivity flags.
    
    Processes columns in batches of 15 to avoid overwhelming the AI model.
    
    Args:
        table_catalog: Catalog name
        table_schema: Schema name
        table_name: Table name
    
    Returns:
        List of ColumnInfo objects with sensitivity classification
    
    Raises:
        Exception: If table metadata cannot be fetched or AI classification fails
    """
    # Initialize DSPy if not already done (only happens once globally)
    initialize_dspy()
    
    # Create labeler predictor
    labeler = dspy.Predict(PIILabeler)
    
    # Fetch table metadata using Databricks SDK
    client = WorkspaceClient()
    full_table_name = f"{table_catalog}.{table_schema}.{table_name}"
    table = client.tables.get(full_name=full_table_name)
    
    # Prepare column data for AI classification
    columns = []
    for clm in table.columns:
        columns.append({
            "table_name": str(full_table_name),
            "column_name": str(clm.name),
            "data_type": str(clm.type_text),
            "comment": str(clm.comment) if clm.comment else ""
        })
    
    # Process columns in batches of 15
    BATCH_SIZE = 15
    column_info_list: List[ColumnInfo] = []
    
    for i in range(0, len(columns), BATCH_SIZE):
        batch = columns[i:i + BATCH_SIZE]
        
        # Run AI classification on this batch
        pred = labeler(inputs=batch)
        
        # Process results and create ColumnInfo objects
        for r in pred.results:
            col_name = getattr(r, "column_name_out", "") or getattr(r, "column_name", "")
            classification = getattr(r, "classification", "no mask") or "no mask"
            is_sensitive = classification.strip().lower() == "mask"

            # Map the input metadata back for this column
            src = next(
                (c for c in batch if c["column_name"] == col_name),
                None,
            )

            column_info = ColumnInfo(
                column_name=col_name,
                data_type=src["data_type"] if src else getattr(r, "inferred_data_type", ""),
                comment=src["comment"] if src else None,
                is_sensitive=is_sensitive,
                ai_description=getattr(r, "reasoning", None),
                category="phone" if getattr(r, "is_phone_number", "N") == "Y" else None,
                reasoning=getattr(r, "reasoning", None),
                confidence=90 if is_sensitive else 30,
            )
            column_info_list.append(column_info)
    
    return column_info_list


def get_sensitive_columns(
    table_catalog: str,
    table_schema: str,
    table_name: str
) -> List[str]:
    """Get list of sensitive column names from a table.
    
    This is a convenience function that returns only the names of columns
    detected as sensitive/PII.
    
    Args:
        table_catalog: Catalog name
        table_schema: Schema name
        table_name: Table name
    
    Returns:
        List of column names that are sensitive
    """
    column_info_list = detect_pii_columns(table_catalog, table_schema, table_name)
    return [col.column_name for col in column_info_list if col.is_sensitive]

