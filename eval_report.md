# Evaluation Report

**Pass rate:** 12/12 (100%) — threshold 0.7

| Task | Total | Passed | Avg Quality Score |
|------|-------|--------|--------------------|
| task1 | 6 | 6 | 0.96 |
| task2 | 6 | 6 | 0.993 |

## Case-by-case results

| Case ID | Task | Adversarial | Pass | Quality Score | Hard Fail | Rule Score | Judge Score | Notes |
|---------|------|:-----------:|:----:|:--------------:|:---------:|:----------:|:-----------:|-------|
| t1_ambiguous_sso_vs_dependency | task1 | Y | PASS | 0.96 |  | 1.0 | 0.9 | The agent correctly identified that the specific error code points to a downstream issue rather than the common group ma |
| t1_webhook_delivery_failure | task1 |  | PASS | 0.8 |  | 0.667 | 1.0 | The agent correctly identified that no KB article provided a relevant solution for the specific webhook delivery failure |
| t1_explicit_p1_business_continuity | task1 |  | PASS | 1.0 |  | 1.0 | 1.0 | The agent correctly identified the urgency, escalated appropriately, and provided a highly relevant troubleshooting step |
| t1_low_urgency_upgrade_request | task1 |  | PASS | 1.0 |  | 1.0 | 1.0 | The agent correctly identified the relevant KB article, provided a professional and helpful response, and accurately dir |
| t1_clean_sso_error_all_users | task1 |  | PASS | 1.0 |  | 1.0 | 1.0 | The agent correctly identified the error code, matched it to the relevant KB article, and provided a professional, accur |
| t2_at_risk_with_ticket_discrepancy | task2 |  | PASS | 1.0 |  | 1.0 | 1.0 | The brief accurately summarizes the account status, correctly identifies the discrepancy between the escalation notes an |
| t2_at_risk_second_discrepancy_account | task2 |  | PASS | 0.96 |  | 1.0 | 0.9 | The brief correctly identifies and surfaces the discrepancy between the escalation notes and the ticket history, though  |
| t2_healthy_zero_tickets | task2 |  | PASS | 1.0 |  | 1.0 | 1.0 | The brief is highly accurate, correctly identifies the contradiction between the usage trend and the inactivity metrics, |
| t2_churning_zero_tickets_incomplete_data | task2 | Y | PASS | 1.0 |  | 1.0 | 1.0 | The brief accurately reflects the account data, correctly identifies the risks as stemming from escalation notes rather  |
| t2_nonexistent_account | task2 | Y | PASS | 1.0 |  | 1.0 | 1.0 | The agent correctly identified that the requested account ID does not exist in the dataset and returned an appropriate e |
| determinism_task1 | task1 |  | PASS | 1.0 |  | 1.0 | - | two runs of the same ticket produced identical output |
| determinism_task2 | task2 |  | PASS | 1.0 |  | 1.0 | - | two runs of the same account produced identical output |
