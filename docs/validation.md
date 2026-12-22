# Example validation matrix

These are prototype checks, not executed GMP qualification protocols. The automated tests are in `test_labflow.py`. The manual checks below are useful for walking through the interface; record your own observations rather than treating the expected values as results.

| ID | Requirement | Procedure | Expected outcome | Automated coverage |
|---|---|---|---|---|
| V01 | Ordered execution | Request measurement before identity/equipment checks | Request rejected | test_order_and_role |
| V02 | Equipment status | Select seeded HPLC-02 for a pending equipment step | Overdue instrument rejected | test_equipment_overdue |
| V03 | Inclusive limits | Configure 95–105; test 95, 105, 94.999 and 105.001 | First two within; latter two outside | test_inclusive_limits_and_calculation |
| V04 | Calculation | Set multiplier 2 and offset 1; enter 47 | Calculated value 95 | test_inclusive_limits_and_calculation |
| V05 | Independent review | Attempt analyst review; then review an OUTSIDE result without acknowledgement | Requests rejected by service | test_order_and_role / test_oos_review_acknowledgement |
| V06 | OOS record | QA acknowledges S-002's OUTSIDE result | Status reviewed; outcome remains OUTSIDE | test_oos_review_acknowledgement |
| V07 | Controlled activation | Try approving a draft without passing evidence | Approval rejected | test_change_validation_and_activation |
| V08 | Historical spec | Activate v2 with lower 99, upper 102; compare old S-001 and new test | Old v1 and WITHIN preserved; new test references v2 | test_historical_version_is_pinned |
| V09 | Historical procedure | Add a checklist to a new workflow version; register new sample | Old four-step workflow unchanged; new five-step workflow | test_workflow_change_preserves_existing_steps |
| V10 | Concurrent revisions | Approve two drafts based on same active version; implement first then second | Second implementation rejected as stale | test_stale_approval_cannot_activate |
| V11 | Append-only records | Try editing/deleting audit and result records with SQLite | Trigger rejects modifications | test_audit_and_result_immutability |
| V12 | Report completeness | Run all saved reports | All return column definitions, even if no matching rows | test_report_queries |
| V13 | API integration | Register two tests for a sample using HTTP, download CSV | Two runs saved; CSV contains sample | test_http_round_trip |

## Manual example: specification revision

1. As configuration user, open Paracetamol / Assay, note the active version, and propose 99–102% with a reason and impact assessment.
2. In a separate demonstration database or using the Python tests, evaluate boundary values and confirm a historical test retains the old version. Enter actual observations as validation evidence.
3. Switch to QA. Confirm approval is blocked if required evidence has not passed. Approve only after reviewing the recorded observations.
4. As configuration user, activate the approved revision. Check the audit report and confirm the previous version is retired and the new one active.
5. Register a fresh sample and compare the pinned revision with S-001. Interpret the result against the applicable revision.

The application does not require a completed manual protocol document or verify the truth of manually entered evidence. That would need a separate controlled validation process.
