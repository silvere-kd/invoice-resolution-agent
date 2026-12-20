# Invoice Exception Agent

An accounts-payable investigator for held invoices. It gathers evidence from the purchase order, invoice, and posted receipts, then proposes a case update for an authorized reviewer.

The agent chooses what evidence to look for next. Application code checks quantities, prices, and tolerances and commits the approved update to a sandbox case record.

## First milestone

Run the published ERPBench-100 invoice task `erpbench-005` from release `v1.0.0`. Keep the tool trace, grader result, and before-and-after SQLite state so we can inspect what the run actually changed. This qualifies the evaluation environment before we build our own workflow. [Published task](https://github.com/blobfishai/erp-agent-simulation/tree/main/benchmark/erpbench100/release/harbor/tasks/erpbench-005)

## First workflow

An invoice bills for ten units and the first receipt accounts for six. The investigator follows a shipment reference to look for a second posted receipt. It proposes revalidation when the evidence supports it or routes the case to receiving when the receipt is missing.

The first implementation is a deterministic workflow with a persisted approval and a database update that can be retried safely. An agent will then use the same tools and policy so we can measure what adaptive investigation adds.

## Verification

- A reviewer can approve the exact proposed update after a service restart.
- A change to the evidence sends the proposal back for review.
- A lost acknowledgment followed by a retry leaves one case update.
- The evaluation compares the agent with the deterministic baseline on decisions, committed state, tool calls, and latency.
