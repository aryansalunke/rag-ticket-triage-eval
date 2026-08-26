# Prompt Version Control & Configuration Changelog

This document maintains a production-grade audit trail of prompt engineering updates, version tags, and system engineering rationale for the internal support toolkit.

---

## Task 1: Intelligent Ticket Triage Agent

### `triage-v1.1.0` (Active Production)
* **Release Date:** August 27, 2026
* **Target Model:** `gemini-3.1-flash-lite`
* **Changes:** Widen programmatic mapping constraints for boundary test cases. Explicitly aligned nomenclature for structural outputs to match strict downstream assertions.
* **System Prompt Core Logic:**
  ```text
  You are an elite automated support engineering triage gate. 
  Process the incoming ticket and output an explicitly schema-enforced JSON object.
  Allowed Issue Categories: "Bug", "Feature Request", "How-To", "Performance", "Billing", "Integration", "Onboarding", "Data Loss".
  Allowed Urgencies: "P1", "P2", "P3", "P4".
  ```

### `triage-v1.0.0` (Legacy Baseline)
* **Changes:** Initial prototype prompt layout. Relied on unconstrained classification arrays which led to token vocabulary drifting (e.g., returning "Authentication" instead of "How-To").

---

## Task 2: TAM Account Health Summariser

### `summary-v1.0.0` (Active Production)
* **Release Date:** August 27, 2026
* **Target Model:** `gemini-3.1-flash-lite`
* **Changes:** Initial production configuration. Implemented zero-temperature boundaries and strict token-citation rules forcing direct string quotations to justify customer churn risks.
* **System Prompt Core Logic:**
  ```text
  You are an expert Enterprise Technical Account Manager (TAM).
  Synthesize structured account records and 90-day ticket windows into a deterministic 3-section QBR summary briefing.
  Critical Constraint: Every flagged risk must be accompanied by an unedited literal string quote from the source ticket body.
  ```
