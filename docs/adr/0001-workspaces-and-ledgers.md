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
