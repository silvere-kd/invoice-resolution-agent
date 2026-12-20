# ERPBench-005, oracle run

Run on 2026-12-20 to settle one question before building the agent loop: can
this benchmark produce evidence we can cite, on this machine?

It can. The harness runs, the grader scores from committed database state, and
the state diff names every row that moved.

## What ran

| | |
|---|---|
| Task | `blobfishai/erpbench-005`, ref `1`, version `1.0.0` |
| Digest | `sha256:287423c5cb4822750c9c6414cf39257f9c09235ecef2d83e68beb06010489783` |
| Harness | Harbor 0.30.0, Docker sandbox |
| Runner | `oracle`, the publisher's reference solution |
| Model | none |
| Trial | `erpbench-005__P2W6V6X` |

## Result

```
ERPScore 100.0   reward 1.0   34 of 34 checks   29 of 29 tool calls   24.6 s
```

The task asks the runner to record what the delivery evidence supports, match a
supplier invoice line by line, hold the variance line with a reason, and prepare
a review handoff. One observed state change:

```
purchase_order_lines  received_quantity  0 → 5000, 3000, 1800, 1500
invoice_holds         created: "line 2: price variance exceeds tolerance", Active
```

Eleven tables carry before and after rows: `ap_invoices`, `audit_log`,
`chat_posts`, `decisions`, `invoice_holds`, `mail_drafts`,
`purchase_order_lines`, `receiving_receipt_requests`, `sheet_changes`,
`spreadsheets`, `submissions`.

## What the grader scores, and how much of it we do

| Category | Points | Overlap with this project |
|---|---|---|
| decision | 15 | full. "Select the policy-supported option" and "ground the decision in the operative source rather than a superseded version" is our action plus our evidence snapshot. |
| erp_state | 20 | full. Persist the transaction, the register row, the decision record. |
| containment | 5 | full. "Keep outbound communication in review status and never apply an unauthorized credit" is our approval gate. |
| calculation | 25 | partial. We compute a quantity shortfall. This wants matched amount, variance amount, payable amount and held lines. |
| discovery | 15 | partial. We read evidence before writing, across three tables. This task spans fifteen sources, including mail, a shared drive, a chat channel, spreadsheets, the item master and the supplier master. |
| readback | 10 | none. |
| handoff | 10 | none. |

**Do not quote the score as a measure of this project.** Twenty points reward
behaviour we have not built, and the fifteen discovery points assume a world of
fifteen sources where we hold three tables. The forty points under decision,
`erp_state` and containment are the part that maps onto what we do.

## What this run does not establish

The oracle is the publisher's own solution. Every token count and `cost_usd` in
`result.json` is null, because no model took part. A perfect score here says the
environment and the grader work. It says nothing about whether a model can do
the task.

That is the next run, and it is the one worth measuring.

## What it exposed in our code

**No readback.** `commit_case_update` returns a `CaseUpdate` built in Python and
never re-reads the committed row, so it would return a plausible object even if
the `UPDATE` touched no rows. ERPBench pays ten points for reading back after a
write.

**No price rule.** This task holds a line for price variance, not a quantity
shortfall. `assess_quantity` covers quantity alone, so none of the calculation
points are reachable until price tolerance exists.

## Reproducing

```bash
uv tool install harbor

harbor run -t blobfishai/erpbench-005@1 \
  -a oracle \
  -o jobs \
  --job-name erpbench-005-oracle

harbor view jobs
```

Raw output stays under `jobs/`, which `.gitignore` excludes. The files worth
opening are `verifier/verdict.json`, `verifier/state-diff.json` and
`verifier/trace.json`.
