# ADR 0001: Workspaces and Separate Ledgers

## Status

Accepted for B1 foundation.

## Context

The ERP already contains a complete Microfinance operating model, including branch
scope, double-entry postings and immutable journals. The platform will add
Business modules for inventory and commerce without changing existing money
behaviour or route URLs.

## Decision

- A workspace is a UI and authorization domain. It is not a separate database.
- Workspace values are `microfinance` and `business`; shared system areas belong
  to `system`.
- Every route declares a workspace and UI type in the route/UI registries. The
  permission middleware remains default-deny and `sync_permissions` synchronizes
  route names.
- Users see a workspace only when at least one active role permission belongs to
  that workspace. The switcher is POST-only and stores the selection in the
  session and `CustomUser.last_workspace`.
- A `Ledger` dimension is added to accounts, fiscal years, periods, mappings,
  voucher sequences, journal entries and reconciliations. Existing rows migrate
  to the `microfinance` ledger. The `business` ledger receives a dedicated chart
  template.
- Trial balances, reconciliations and posting services require and filter a
  ledger. Existing services default to Microfinance unless a reviewed business
  posting explicitly selects `business`.
- Private files use Django storage. Development uses `MEDIA_ROOT`; Render uses
  S3-compatible object storage. Downloads remain permission-, branch- and
  audit-controlled.

## Consequences

- Microfinance URLs remain unchanged.
- Cross-ledger postings and mappings are rejected.
- Business settings and role definitions can be added without assigning roles
  to users automatically.
- Later business transactions can post atomically to the separate ledger while
  retaining existing posting and audit primitives.

## B2 addendum: the stock service

`core/business/services.py` is the **only** way to change stock. Models reject
direct writes: `StockMovement.save()` and `StockLevel.save()` raise unless the
service has authorised the call, querysets refuse `update`, `delete` and
`bulk_*`, and the runtime database role has `UPDATE`/`DELETE` revoked on
`business_stock_movements` (`database/savings_runtime_role.sql`).

- **Source of truth.** `StockMovement` is append-only. `StockLevel`
  (quantity, weighted-average cost, stock value per product and branch) is a
  cache that must equal the replay of the movements. `manage.py reconcile_stock
  [--branch ID]` replays them and exits non-zero on any difference.
- **Locking.** Every call runs inside `transaction.atomic()`, locks the branch,
  product and stock-level rows with `select_for_update()`, then writes the
  movement, the level and the audit entry together.
- **Costing.** Incoming movements recompute the average
  (`new value / new quantity`, rounded half-up to 2 places). Outgoing movements
  use the locked current average. Returns use the original movement's unit cost.
  Quantities are `Decimal(18,3)`, money `Decimal(18,2)`; floats are rejected.
- **Negative stock** is blocked unless `BusinessSettings.negative_stock_allowed`.
- **Idempotency.** Each movement carries an `idempotency_key` unique per user.
  A repeat with the same key and same details returns the original movement
  (`_idempotent_replay = True`); the same key with different details is rejected.
- **Accounting.** Opening, adjustment and damage movements post a balanced
  journal to the **Business** ledger only, via the `inventory`,
  `opening_balance_equity`, `stock_adjustment_gain`, `stock_adjustment_loss` and
  `stock_damage_loss` mappings. Purchases, sales and their returns post nothing
  here; B3 and B4 post their own documents (payable/cash, revenue, COGS).
- **Maker-checker.** `submit_stock_change` posts immediately when the value is
  within `BusinessSettings.stock_approval_limit`; otherwise it creates a pending
  `StockChangeRequest` that a *different* user approves
  (`approve_stock_change`) or rejects (`reject_stock_change`).

Functions for later phases:

| Function | Used by | Effect |
|---|---|---|
| `receive_stock(request, product_id, branch_id, quantity, unit_cost, ...)` | B3 | Purchase receipt; recalculates average cost |
| `issue_stock(request, product_id, branch_id, quantity, selling_price, ...)` | B4 | Sale at current average cost; `movement.total_cost` is COGS |
| `return_stock(request, original_movement_id, quantity, ...)` | B3, B4 | Sales or purchase return at the original line's cost; cannot exceed the original quantity |
| `submit_stock_change`, `approve_stock_change`, `reject_stock_change` | B2 UI | Opening, adjustment and damage with maker-checker |
| `reconcile_stock_levels(branch_ids=None)` | command, tests | Returns a list of differences |

B3 and B4 must call these functions inside their own `transaction.atomic()`
and pass their document number as `reference_document` and a per-document
`idempotency_key`.
