# INVENTORY-F1 PRD: Stock adjustment export

## Problem and evidence
Reconciling a month's stock adjustments against the ledger takes finance two days.

## Stories
### S-1 Export a month's stock adjustments as CSV
- AC-1.1 (must, e2e:api) Given stock adjustments exist for March, when I request March's export, then I receive a CSV.
### S-2 Only finance may export
- AC-2.1 (must, integration) Given a user outside finance, when they request an export, then the answer is 403.

## Non-functional requirements (S-0)
- AC-0.1 (must, nfr) A month's export completes within 30 s (the user's word).

## Non-goals
- Adjustments of other warehouses' currencies
- A scheduled export

## Assumptions
None.

## Open questions
None.
