# Phase 8 Conformance and Security Review

**Review date:** 2026-11-29
**Scope:** B1 close-out and B2 (products and inventory) on `feature/business-module`.
**Method:** Full PostgreSQL pytest suite, focused XSS, route-audit and UI checks, Playwright smoke tests, Ruff, Bandit, pip-audit and detect-secrets. Status is `Done` only where the relevant implementation and test evidence pass; external bucket/IAM, hosted CI and host operations remain separate.

## Current B1 verification

| Request | Status | Current evidence and remaining verification |
|---|---|---|
| Full PostgreSQL suite | Done | `pytest -vv --tb=long --color=no --strict-config --strict-markers`: 1,824 passed, 312 subtests passed, zero failures/errors/skips (229.25s). |
| Stored-XSS matrix | Done | Nine focused cases passed across safe templates/JS sinks, member details, loan/savings grids and popups, collection pages, and report exports. |
| UI conventions and route audit | Done | Eight UI tests passed; all 154 page routes rendered and zero routes need fixtures. The route mutation audit passed 1,444 cases. |
| Playwright smoke | Done | Desktop layout: one test passed at 1366×768 and 1920×1080. Chromium responsive smoke visited 86 HTML routes across phone/tablet/desktop with zero failures. |
| Ledger migration safety | Done | Empty up/down, populated financial snapshots, and protected reverse migration tests pass; existing report totals, reconciliations, journal counts/totals remain unchanged. |
| Explicit ledger and runtime database permissions | Done | AST call-site test requires explicit ledgers; runtime-role test denies mutation of posted journals in both ledgers. |
| Storage controls | Partial | Upload validation, branch-scoped access/auditing, local photo/KYC flows, copy-command behavior, environment validation and fake-client `verify_storage` tests pass. No signed/public URL is issued; downloads stream through the authenticated view. A live bucket/IAM check remains unrun. |
| Production MFA and deploy check | Done | Production requires `MFA_ENFORCEMENT_MODE=all`; `ProductionDeployCheckTests.test_check_deploy_passes_with_production_mfa_environment` passes and asserts zero warnings. A direct check in this working tree is correctly blocked by the ignored local settings file; the isolated production-like test excludes it. |
| Dependency, code and secret scans | Done | Ruff/Bandit pass; pip-audit reports no known vulnerabilities. The detect-secrets baseline contains 47 reviewed false positives (46 keyword, one bundled-font code point); current-file and full branch-history scans report no unreviewed finding. |
| B1 approval | Partial | Local verification gates pass. Approval remains pending until external bucket/IAM validation. |

## B2 verification (products and inventory)

| Request | Status | Evidence |
|---|---|---|
| Categories, units, products, images | Done | `core/business/models.py`, `ProductImageTests` (validation, re-encoding, random names, private branch-scoped streaming). |
| Append-only stock ledger and stock levels | Done | Model guards, `StockServiceTests.test_stock_rows_cannot_be_changed_outside_stock_service`, runtime-role immutability test. |
| Weighted average, returns, negative stock | Done | Golden example, return-at-original-cost and negative-stock tests. |
| Opening, adjustments, damage with maker-checker and audit | Done | `test_above_limit_change_requires_different_checker_and_posts_business_journal`, `BusinessRouteTests.test_product_creation_and_stock_change_are_audited`. |
| Business-ledger-only postings | Done | `test_opening_stock_posts_only_to_business_ledger` (balanced journals; Microfinance trial balance unchanged). |
| Concurrency and idempotency | Done | `StockConcurrencyTests`, idempotent-key tests. |
| Stock equals movements; `reconcile_stock` | Done | Randomized invariant test, reconcile command and drift-detection tests. |
| Pages, permissions, export/print | Done | `BusinessRouteTests` (403/404/405, CSV export, escaping); UI convention test. |
| Imports (products, opening stock) | Done | `core.bulk_imports.tests` opening-stock import and product import cases. |
| Full suite | Done | `pytest`: 1,981 passed, 314 subtests, zero failures/errors/skips. |
| Playwright smoke | Done | Layout test passed; responsive audit visited 93 routes across 12 viewports, 0 failures. |
| Live bucket/IAM verification | Partial | Unchanged from B1; `verify_storage` is run by the owner. |

The older conformance matrices and run records below are historical snapshots;
the table above is the current B1 close-out evidence.

## Version-one close-out

| Deliverable | Status | Evidence |
|---|---|---|
| Secure active-loan opening-balance Excel import | Done | Implemented in `core/bulk_imports/`; PostgreSQL tests cover a golden remaining schedule, accrued interest and penalties, PAR, balanced principal-only opening journal, subledger/ledger equality, branch isolation, maker-checker audit, repeat approval and atomic rollback after a late failure. |
| Role-specific daily workflow guide | Done | `docs/USER_GUIDE.md` gives role steps, menu/direct paths and expected results. |
| End-to-end UAT plan | Done | `docs/UAT_PLAN.md` has 16 acceptance scenarios and pass/fail fields. |
| Data migration guide | Done | `docs/DATA_MIGRATION.md` defines workbook columns, order, reconciliations, cut-over and rollback. |
| PostgreSQL full suite and local quality gates | Done | Current B1 verification above records the complete PostgreSQL suite and requested local gates; host operations and hosted CI remain external. |

### Remaining work

**Needs infrastructure or a person**

- Validate the Ubuntu/systemd/Nginx deployment on a provisioned host, including
  live HTTPS, startup, private-media, health and rollback smoke tests.
- Run the age-encrypted backup and restore round trip with configured keys and
  verify the restored database and private media together.
- Configure and observe hosted CI, including GitHub Environment reviewers and
  a runner with the required labels; retain the workflow run URL as evidence.
- Obtain an independent security review/penetration test and remediate its
  findings.
- Have local regulatory/accounting owners approve jurisdiction-specific
  privacy, retention, tax, AML/KYC and financial-report settings.
- Complete staff UAT, training, cut-over approval, staging performance
  repetition and production incident/monitoring setup.
- Assign the repository license, maintainers, support contact and private
  vulnerability-reporting contact before external distribution.

**Optional future features**

- Public API and field-officer mobile/offline application.
- Payment/mobile-wallet and SMS gateway integrations.
- Credit-bureau checks, fixed deposits/DPS, micro-insurance, HR/payroll,
  fixed assets, multi-currency and member self-service.

The `Risk` column estimates the impact of a conformance gap; it is not the security-review severity classification. Security vulnerability severities are listed separately below.

## Conformance matrix

| ID | Requirement | Status | Evidence (implementation and test) | Risk | One-line fix |
|---|---|---|---|---|---|
| 1.1 | Platform provides login, dashboard, branch and user/role administration, and popup CRUD | Done | `core/accounts/`, `core/branch/`, `templates/base.html`; `test_ajax_popup_routes_return_fragments_and_keep_frame_denial`, `test_popup_save_uses_standard_json_envelope_for_success_and_validation` | Low | Keep route and popup regression tests in CI. |
| 1.2 | Complete MFI lifecycle and management information | Partial | Implemented modules in `core/loans/`, `core/savings/`, `core/collections/`, `core/accounting/`, `core/reports/`; README sections 7.1–7.11 identify remaining gaps | Medium | Close remaining lifecycle, accounting, organization and control gaps before claiming full ERP coverage. |
| 1.3 | Financial figures trace to transactions and actors | Partial | `core/audit/`; `test_every_route_audits_successful_state_changing_requests`; section 13 identifies retention and event-specific gaps | Medium | Complete event coverage and retention/archival controls. |
| 1.4 | Branch-oriented UX and simple daily workflows | Partial | `templates/`, `core/common/popup.py`; popup tests pass, but section 17 still lists missing UX standards | Low | Complete the missing UX standards listed in section 17. |
| 1.5 | Security and data integrity are enforced for money and personal data | Partial | `core/accounts/`, `core/audit/`, `core/common/upload_validation.py`; details below under sections 11–13 | High | Resolve the outstanding security findings in the proposed order below. |
| 2.1 | Business background and MFI lifecycle are described (documentation-only requirement) | Done | `README_Django_ERP.md`, sections 2.1–2.4 | Low | None. |
| 3.1 | Financial traceability, management reporting and branch operation goals | Partial | Report, loan, savings, collection and audit tests cited below; complete operational scope remains unfinished | Medium | Close partial modules and end-to-end reconciliation gaps. |
| 3.2 | Version-one scope includes authentication, branches, members, savings, loans, collections, accounting, reports, audit, settings and supporting modules | Partial | Apps and tests exist under `core/`; see section 7 rows | Medium | Finish every section 7 item currently Partial or Missing. |
| 3.3 | Native mobile, payment gateway, credit bureau, HR/payroll, insurance, and public REST API are out of scope (documentation-only requirement) | Done | `README_Django_ERP.md`, sections 3.3 and 23 | Low | Keep excluded scope explicit. |
| 4.1 | Suggested roles are configurable and assigned to users | Partial | `core/accounts/models.py`, `core/accounts/views.py`; `test_assigned_role_grants_only_its_active_route` | Medium | Implement and test the documented default-role/bootstrap workflow and least-privilege role policies. |
| 4.2 | Multiple roles combine permissions as a union | Partial | `UserRole` and route-permission implementation in `core/accounts/`; no dedicated union-behavior evidence was identified | Medium | Add a focused multiple-role union test and document the resulting behavior. |
| 4.3 | Super Admin, Admin, Branch Manager, Accountant, Cashier, Field Officer and Auditor have the documented access boundaries | Partial | Route RBAC exists; no complete role-to-action acceptance matrix is present | High | Add and test the documented role/action matrix before operational use. |
| 5.1 | Python 3.12, pinned Django, PostgreSQL, Django ORM/migrations, templates, Bootstrap/jQuery/jqGrid | Done | `requirements.txt`, `ERP/settings.py`, migrations, `templates/`; full PostgreSQL suite and `ruff check .` pass | Low | Keep dependency pins and migration checks current. |
| 5.2.a | Environment variables or dotenv for secrets and environment-specific settings | Partial | `ERP/settings.py`, `.env.example`; environment configuration exists but settings are not split into base/dev/prod modules | Medium | Keep environment-only secrets and document the active settings module. |
| 5.2.b | Argon2 password hashing | Done | `ERP/settings.py`; password hashers include Argon2 | Low | Keep Argon2 first in the production hasher list. |
| 5.2.c | django-axes brute-force protection | Partial | Axes configured in `ERP/settings.py`; lockout audit test exists, but lockout enforcement is not proven | Medium | Add threshold, cooldown and reset-on-success tests. |
| 5.2.d | Content Security Policy | Done | `core/common/middleware.py`; `ContentSecurityPolicyTests.test_policy_blocks_inline_and_external_scripts` and `test_templates_have_no_inline_scripts_external_assets_or_event_handlers` | Medium | Keep policy tests and dependency pins current. |
| 5.2.e | MFA for administrators | Done | Production MFA is enforced for every user with TOTP enrollment/verification, encrypted device secrets and replay-counter checks; the production-like deploy check requires `MFA_ENFORCEMENT_MODE=all`. | High | Protect the stable encryption key and retain controlled account-recovery procedures. |
| 5.2.f | WhiteNoise or Nginx static-file serving | Partial | `deploy/nginx.conf` serves release static files; Nginx syntax/runtime validation is pending | Low | Validate the site configuration and static-file smoke test on Ubuntu. |
| 5.2.g | Gunicorn behind Nginx/TLS | Partial | Hardened systemd Gunicorn/Celery units, TLS proxying and internal private-media routing exist; host deployment is not validated | Medium | Validate systemd/Nginx and run an HTTPS/private-media smoke test. |
| 5.2.h | Celery background jobs | Partial | Celery worker/beat services are configured; existing management-command jobs have not been migrated or verified as Celery tasks | Low | Keep actual scheduled-job implementation/status explicit. |
| 5.2.i | Shared Redis cache for production configuration | Done | `ERP/settings.py` reads `REDIS_URL`; permission/settings decisions remain DB-authoritative | Low | Keep Redis optionality/failure behavior documented. |
| 5.2.j | Excel export/import with openpyxl | Done | `openpyxl` imports/exports and tests in `core/reports/` and `core/bulk_imports/` | Low | Keep dependency pins and malicious-file tests. |
| 5.2.k | PDF export for registered reports | Done | PDF report tests in `core/reports/tests.py` | Low | Keep export parity tests. |
| 5.2.l | Pillow image handling for tested photo uploads | Done | `core/common/upload_validation.py`; branch image upload validation tests | Medium | Add explicit re-encoding/metadata-removal assertions. |
| 5.2.m | pytest/pytest-django/factory_boy testing | Partial | PostgreSQL pytest suite runs; not every listed test helper/tool is established | Low | Keep the PostgreSQL suite and declare the exact test dependencies. |
| 5.2.n | Playwright end-to-end testing | Missing | No Playwright suite/workflow found | Medium | Add browser tests for critical user flows. |
| 5.2.o | Ruff, Black, Bandit, pip-audit and optional typing | Partial | Ruff, Bandit and pip-audit pass locally; Black/type-check gates remain absent from CI | Medium | Add approved Black/type-check gates if required by project policy. |
| 5.2.p | Structured logging, monitoring/Sentry | Partial | JSON request-ID logs and redaction exist; monitoring, alerting and Sentry integration are absent | Medium | Configure and exercise monitoring and alert delivery. |
| 5.2.q | CI/CD | Partial | `.github/workflows/quality.yml` defines PostgreSQL tests/scans, scratch restore and approval-gated Linux release; no current hosted run or external environment configuration is evidenced | Medium | Run the workflow and configure required reviewers plus the Linux test runner. |
| 5.4 | One ORM and migration framework | Done | `ERP/settings.py`, Django models and migrations; no SQLAlchemy production connection | Medium | Convert/retire any remaining historical schema instructions before deployment. |
| 6.1 | Browser → middleware → views/forms → services → ORM → PostgreSQL flow | Partial | Apps use Django views, services, models and managers; architecture diagram in README is target-state and does not fully match deployment | Medium | Reconcile the architecture diagram with the actual cron runner, cache, database and file-storage configuration. |
| 6.2 | Security middleware, validation, atomic money services, database constraints, escaped templates | Partial | Implemented across apps; see security matrix and financial controls below | High | Close the reported security and integrity gaps and add coverage where marked Partial. |
| 6.3 | Project structure accurately identifies existing modules and planned modules | Partial | `core/` contains accounting, audit, bulk_imports, collections, configuration, loans, notifications, reports and savings, but README section 6.3 omits or labels several existing apps as planned | Low | Refresh section 6.3 to match the checked-in tree; note members live in `core/branch/`. |
| 6.4 | Request lifecycle applies authentication, authorization, branch scope, transaction and audit | Partial | `core/accounts/`, `core/branch/middleware.py`, `core/audit/middleware.py`; route audit tests pass, but security matrix identifies missing CSRF/XSS coverage | High | Close the control and test gaps in section 11. |
| 7.1.a | Login, logout, user CRUD and role assignment | Done | `core/accounts/`; `test_user_edit_does_not_allow_privilege_flag_escalation`, role and route tests | Medium | Add complete role-action acceptance coverage. |
| 7.1.b | Password change/reset, single-use time-limited reset, forced first-login/admin-reset change | Missing | No reset/forced-change implementation or corresponding test found; README marks these Planned | High | Implement secure reset and forced-change workflows before production authentication. |
| 7.1.c | Configurable policy, history/expiry, generic login errors and lockout | Partial | Argon2, validators and Axes in `ERP/settings.py`; password history/expiry and generic error requirement remain unproven | Medium | Add the documented policy/history and non-enumeration tests. |
| 7.1.d | Logout flushes session; login, failure, logout, lockout and password changes are audited | Partial | Authentication audit signals in `core/audit/`; `test_axes_lockout_signal_creates_audited_system_activity`; no complete event matrix | Medium | Add missing password-change/reset and failure-event producer tests. |
| 7.2.a | Branch CRUD, search, hierarchy, switcher and explicit grants | Partial | `core/branch/`; `test_moving_branch_updates_three_level_descendant_paths`, `test_explicit_branch_access_can_be_selected_but_not_forged` | Medium | Finish branch lifecycle and operational rules; add complete hierarchy move race cases. |
| 7.2.b | Deactivation blocked when active loans/sheets/unposted transactions exist; branch code immutable after transactions | Partial | Branch soft-delete and branch tests exist; complete deactivation guard evidence not identified | High | Add service checks and regression tests for each documented blocker. |
| 7.3.a | Member profile, branch-prefixed code, status history, center/group assignment | Partial | `core/branch/models.py`, `core/branch/member_service.py`; member and branch tests | Medium | Complete member lifecycle and ownership/history coverage. |
| 7.3.b | KYC document types, expiry, verification/rejection reason and required-document loan eligibility | Partial | KYC model/views and `test_kyc_rejection_requires_a_reason_and_verification_is_audited`; complete document policy and loan eligibility integration not proven | High | Test expiry, required verified identity, and loan-approval enforcement end to end. |
| 7.3.c | Photo/KYC upload validation and private authorized downloads | Partial | `core/common/upload_validation.py`, `core/branch/views.py`, branch upload tests; download authorization test is absent and default private path is not guaranteed outside web root | High | Configure an external private root and test denied cross-user/cross-branch downloads. |
| 7.3.d | Member status action rules and every status change reason/audit | Partial | Status form/service and audit components exist; full action matrix is not evidenced | Medium | Add parametrized status/action and audit tests. |
| 7.4.a | General/compulsory and individual/group savings, transaction statements and reports (covered scope) | Done | `core/savings/`; `test_account_statement_and_pagination_partial_render`, group contribution and balance report tests | Medium | Complete the remaining automation and optional transfer scope. |
| 7.4.b | Withdrawal limits/approval, no overdraft, reversal, interest, tax and automatic ledger posting (covered scope) | Done | `core/savings/services.py`; `test_withdrawal_cannot_breach_available_balance_or_product_minimum`, `test_interest_uses_daily_balances_and_posts_tax_in_the_same_ledger_entry`, `test_two_simultaneous_withdrawals_cannot_overdraw_account` | Low | Keep reconciliation and concurrency tests. |
| 7.4.c | Interest scheduler and optional transfers | Partial | Management command `post_savings_interest`; README says no scheduler is provisioned and optional transfers remain outside completed scope | Low | Provision a scheduler only when operations approve. |
| 7.5.a | Loan product, application, eligibility, approval tiers, disbursement, schedules, repayments and lifecycle (approved Phase 5 scope) | Done | `core/loans/`; README section 7.5 lists PostgreSQL evidence, including golden schedules, maker-checker and lifecycle tests | Medium | Maintain the evidence suite and add future changes to its scope. |
| 7.5.b | Penalties, fees, repayment allocation, rescheduling, settlement, write-off/recovery and PAR (approved Phase 5 scope) | Done | `core/loans/tests.py`: `test_late_penalty_is_assessed_capped_and_allocated_before_interest`, `test_reschedule_preserves_old_version_and_is_idempotent`, settlement and classification tests | Low | None for the approved Phase 5 scope. |
| 7.5.c | Loan statement/history, scoped exports and forged-ID isolation (approved Phase 5 scope) | Done | `test_statement_history_and_classification_exports_render`, `test_branch_scope_blocks_forged_ids_for_loan_lifecycle_routes` | Low | Preserve tests for every new loan route. |
| 7.6.a | Collection sheet generation, entry, reconciliation and atomic posting (tested workflow) | Done | `core/collections/`; `test_generation_is_idempotent_and_includes_expected_installment`, reconciliation and posting tests | Medium | Complete any remaining reversal/report corner cases. |
| 7.6.b | Maker-checker sheet reversal and branch isolation | Done | `test_collection_sheet_reversal_is_safe_under_concurrent_approval`, `test_forged_branch_ids_cannot_open_enter_submit_reconcile_post_or_export` | Low | Keep runtime immutability coverage. |
| 7.7.a | Chart of accounts, system mappings, balanced journals and posting/reversal | Partial | `core/accounting/`; loan/savings/collection posting tests; section 7.7 notes fiscal close/drill-down remain | High | Complete fiscal-year closing and account-level drill-down controls. |
| 7.7.b | Manual voucher series and maker-checker approvals | Partial | Journal workflow and approval code exist; complete gap-free numbering/approval evidence not identified | Medium | Add voucher sequence and maker-checker acceptance tests. |
| 7.7.c | Cash/bank/subledger reconciliation and trial balance | Partial | Reconciliation/trial-balance screens and financial report test exist; physical cash and bank-statement workflows are not fully evidenced | High | Complete reconciliation workflows and prove subledger-to-ledger equality. |
| 7.8.a | Registered reports, permissions, filters, server paging, totals and audited Excel/PDF export for listed catalog | Done | `core/reports/registry.py`; `test_every_registered_report_requires_its_own_route_permissions`, `test_every_registered_report_exports_audited_openpyxl_and_pdf_files` | Low | Keep registry tests synchronized with new reports. |
| 7.8.b | Full listed report catalog and branch/head-office filtering | Partial | README describes 36 registered reports; registry/report tests cover the implemented catalog, while several report groups remain incompletely evidenced | Medium | Track report-by-report data-source and filter acceptance evidence. |
| 7.9.a | Append-only audit records, request mutation audits and audit UI for covered events | Done | `core/audit/`; `test_postgresql_trigger_rejects_direct_audit_log_mutation`, `test_every_route_audits_successful_state_changing_requests` | Medium | Extend event-specific producers and retention coverage. |
| 7.9.b | Job/integration event producers, failure events and retention/archive | Partial | `core/notifications/services.py` produces job and failed-integration events; retention/archival remains unimplemented | Medium | Implement approved retention/archive policy and tests. |
| 7.10.a | Per-screen settings permission, validation, audit and immediate effects on covered screens | Done | `core/configuration/`; `test_settings_screens_and_mutations_require_their_own_permission`, `test_system_configuration_is_validated_audited_and_effective_immediately` | Low | Keep the settings registry and tests aligned. |
| 7.10.b | User preferences, selected language and complete translations | Partial | `test_user_preferences_only_update_the_logged_in_user`; selected language applies but translation catalogs are incomplete | Low | Add catalogs and remove remaining hard-coded UI strings. |
| 7.11.a | Centers, groups, staff and field-officer assignments | Partial | Models/screens in `core/branch/`; branch-scoped organization tests | Medium | Complete lifecycle, role assignment and operations coverage. |
| 7.11.b | Dashboard cards are seeded, permission-aware and branch-scoped | Done | `core/accounts/`; `test_dashboard_has_seeded_metrics_for_every_card` | Low | None. |
| 7.11.c | Day-end close/reopen, holidays and closed-date posting guards (covered workflow) | Done | `core/branch/day_end_service.py`; `test_day_close_locks_business_date_before_concurrent_journal_posting` | Low | Keep concurrency and reopen audit tests. |
| 7.11.d | Notification inbox, templates, opt-out, branch scope, async email, idempotency and retries (implemented channels/events) | Done | `core/notifications/`; `test_notification_generation_is_idempotent_per_recipient_event_and_day`, `test_delivery_respects_opt_out_changed_after_notification_creation`, `test_template_placeholders_are_validated` | Medium | Keep retry/job-event coverage; SMS gateway automation remains excluded. |
| 7.11.e | Secure member/savings/GL/loan opening-balance Excel imports, all-or-nothing, maker-checker, balanced journals and idempotency | Done | `core/bulk_imports/`; import service tests cover row validation, idempotency, branch checks, malicious uploads, balanced entries, loan schedule/PAR/accounting, maker-checker and late rollback | Medium | Retain the PostgreSQL regressions and reconcile each batch after import. |
| 8.1 | Flat/declining loan math, rounding and golden examples | Done | `core/loans/tests.py`: `test_flat_golden_schedule_rounds_last_installment_and_balances`, `test_declining_golden_schedule_has_expected_first_installment_and_totals` | Low | Preserve worked examples as golden tests. |
| 8.2 | Savings daily/minimum balance interest, periodic posting and withholding tax (implemented methods) | Done | `core/savings/tests.py`: `test_interest_uses_daily_balances_and_posts_tax_in_the_same_ledger_entry` | Low | Provision external scheduling when operationally approved. |
| 8.3 | Penalty caps, processing/insurance fees, settlement and reasoned waiver (covered loan scope) | Done | Loan penalty, fee and settlement tests cited in section 7.5 | Low | Maintain product-specific boundary tests. |
| 8.4 | Repayment order, oldest overdue first and configurable overpayment handling (covered loan scope) | Done | Loan allocation, refund and savings-transfer tests in `core/loans/tests.py` | Low | Keep idempotency and ledger balance assertions. |
| 8.5 | PAR calculations/classification and dashboard buckets (tested scope) | Done | `test_classification_report_uses_configured_par_buckets`; seeded dashboard tests | Low | Confirm regulator-specific thresholds before go-live. |
| 8.6 | Cycle limits, concurrent loan limits, compulsory savings and tiered approval (tested loan scope) | Done | Loan eligibility and approval-tier tests in `core/loans/tests.py` | Low | Review institution-specific defaults. |
| 8.7 | Decimal money, configured rounding, currency and UTC/business dates | Partial | Decimal fields and time-zone settings exist; complete currency/rounding boundary coverage is not shown | Medium | Add rounding, currency-format and UTC/business-date boundary tests. |
| 9.1 | Double entry, immutable posted ledger, subledger source-of-truth and closed periods | Partial | Accounting and runtime-role migrations/tests; section 7.7 identifies remaining accounting controls | High | Complete fiscal close, ledger drill-down and full subledger reconciliation. |
| 9.2 | Automatic postings for savings, loans, collections, fees, penalties, provisions, write-offs and recovery | Partial | Automated savings/loan/collection posting tests; not every listed mapping/event has direct evidence | High | Add one balanced-journal test for every listed posting event and missing mapping rollback. |
| 9.3 | Worked example journals balance for covered postings | Done | Loan/savings financial tests and `test_financial_reports_balance_and_match_posted_ledger` | Low | Keep examples aligned with tested rates and fees. |
| 9.4 | Gap-free branch/fiscal-year/type voucher sequence | Partial | Voucher-sequence model exists; no evidence of gap-free concurrent acceptance test | Medium | Add concurrency and rollback tests for number allocation. |
| 9.5 | Loan, savings, cash, bank and trial balance reconciliations | Partial | Trial balance/report reconciliation tests; physical cash and bank statement matching not fully evidenced | High | Complete and test all reconciliation sources. |
| 10.1 | Loan lifecycle transitions and business-date overdue status (tested lifecycle) | Done | Loan state-transition, schedule, payment and status tests in `core/loans/tests.py` | Low | Preserve transition matrix tests. |
| 10.2 | Collection sheet lifecycle and invalid-transition rejection | Done | `test_lifecycle_rejects_bad_transitions_and_collector_cannot_verify` | Low | Keep role/transition tests. |
| 10.3 | Login redirect, safe `next`, authorization and 403 behavior | Partial | Middleware and role tests in `core/accounts/`; exhaustive framework-route and malicious-next evidence is incomplete | High | Add full route-class and redirect acceptance tests. |
| 10.4 | Day-end checklist, branch date lock and audited reopen (covered workflow) | Done | Branch day-end tests and concurrent journal-posting test | Low | Keep reopen reason/audit assertions. |
| 11.1 | Route permission and authenticated access behavior | Partial | `core/accounts/middleware.py`; route permission tests; classification coverage excludes some framework routes | High | Classify all URL patterns, including administrative/framework routes. |
| 11.2 | Authentication, role middleware and ORM RBAC model (implemented behavior) | Done | `core/accounts/`; `test_assigned_role_grants_only_its_active_route`, `test_route_registry_excludes_public_and_authenticated_only_routes` | Medium | Add the remaining route and privileged-role tests listed below. |
| 11.3.a | Default-deny and route classification | Partial | `core/accounts/middleware.py`; route classification test checks named application routes, not every framework route | High | Extend the classifier to every resolver route and fail closed for unclassified patterns. |
| 11.3.b | Only superuser bypasses role checks; staff flag is not a business role | Partial | Reviewer evidence: `core/accounts/middleware.py:44-56` grants superuser bypass; full role-bypass regression matrix is absent | Medium | Add tests proving `is_staff` alone is denied and superuser access is explicitly audited. |
| 11.3.c | Stable route names and permission keys; permission sync never auto-grants | Partial | `core/accounts/management/commands/sync_permissions.py`; route registry tests | Medium | Test removed-route deactivation and no automatic role grants. |
| 11.3.d | Mutations are POST-only and CSRF-protected; AJAX sends token | Partial | `ERP/settings.py`, `static/js/script.js`, `static/js/popup.js`; method tests pass, but no explicit CSRF rejection tests were found | High | Add CSRF-enforced client tests for every mutating route and AJAX flow. |
| 11.3.e | Object-level branch/ownership checks are independent of route permissions (tested routes) | Done | Branch/loan/report/import forged-ID tests, including `test_branch_scope_blocks_forged_ids_for_loan_lifecycle_routes` | Medium | Keep forged-ID tests for every new detail/export/download route. |
| 11.3.f | Permission revocation applies on the next request across workers | Partial | `core/configuration/services.py` and DB-authoritative permission reads; `test_permission_revocation_is_immediate_across_clients_with_shared_cache_config` uses clients, not separate worker processes | Medium | Add an integration test using two independent processes/workers sharing the configured cache. |
| 11.4 | Permission sync, readable role matrix, protected system roles and audited changes | Partial | `sync_permissions`, role views and audit tests exist; complete role-delete/default seeding and old/new value coverage is incomplete | Medium | Complete role lifecycle and verify no new permission is granted by default. |
| 11.5.a | Argon2, password policy, password confirmation and Axes lockout | Partial | `ERP/settings.py`; lockout audit test exists, but lockout enforcement and password history/expiry are not fully tested | Medium | Add acceptance tests for each configured validator and lockout threshold/cool-off. |
| 11.5.b | Password reset, forced password change, generic errors, safe redirect and account deactivation | Partial | Password reset, forced change, generic errors and deactivation remain planned gaps; production MFA is enforced separately. | High | Implement the separately planned password/account lifecycle flows. |
| 11.5.c | Idle and absolute session expiry | Done | `core/accounts/middleware.py` enforces both deadlines; the full PostgreSQL suite passes controlled-clock expiry tests | Medium | Preserve the controlled-clock regression when changing session handling. |
| 11.6.a | Production DEBUG, hosts, secret, HTTPS, cookies and HSTS settings | Partial | Current `check --deploy` passed with a strong ephemeral key, reserved example host and production-like settings; deployment-specific values and live proxy behavior were not validated | High | Validate the actual deployment environment and proxy configuration before rollout. |
| 11.6.b | Database uses TLS and validates its certificate in production | Partial | Production settings reject `allow`/`prefer`/`disable`, default to `require`, and use `verify-full` with `DB_SSL_CA_PATH`; no live handshake is evidenced | Medium | Run TLS-mode tests and validate against the deployed PostgreSQL CA/hostname. |
| 11.7.1 | Default-deny access control, route classification and bypass policy | Partial | See rows 11.1–11.3; route tests do not classify every framework route and superusers bypass | High | Complete route coverage and privileged-account protection. |
| 11.7.2 | CSRF protection for every form, mutation and AJAX request | Partial | CSRF middleware and AJAX header are configured; explicit CSRF rejection tests are absent | High | Add enforced CSRF tests across all mutations and AJAX saves. |
| 11.7.3 | CSP, self-hosted vendor files, no inline scripts and security headers | Done | `core/common/middleware.py`, `ERP/settings.py`, pinned `package.json`/`package-lock.json`, self-hosted `static/vendor/`; CSP and whole-template policy tests pass | Medium | Retain same-origin-only script policy and test new templates/assets. |
| 11.7.4 | Password reset, forced change and lockout | Partial | Axes protects password login and production MFA is enforced; password reset and forced change remain absent. | High | Implement remaining password flows; retain Axes lockout. |
| 11.7.5 | Idle and absolute session expiry | Done | Idle and absolute middleware are implemented; controlled-clock tests pass in the full PostgreSQL run | Medium | Retain the timeout regressions. |
| 11.7.6 | Private media, upload validation, permission and branch-scoped download | Partial | Upload validation and X-Accel internal media responses are implemented; anonymous/permission/branch download tests remain incomplete | High | Run/add download authorization and branch-denial tests. |
| 11.7.7 | Template escaping and jqGrid cell encoding | Partial | Source regressions scan templates/Python and JavaScript markup sinks; every first-party jqGrid is checked for `autoencode: true`. PostgreSQL stored-payload tests cover branch/member/KYC/product/collection/report examples including grids, popups and exports. The full field-by-field browser matrix remains open. | Medium | Complete remaining field-specific browser coverage before claiming exhaustive XSS verification. |
| 11.7.8 | ORM-only SQL or parameterized raw SQL in reviewed source | Done | Reviewer found no production raw-SQL/cursor execution in `core/` or `ERP/` | Low | Keep raw SQL review and bound-parameter requirement. |
| 11.7.9 | Mass-assignment and IDOR prevention | Partial | Explicit forms and branch-scoped/forged-ID tests exist; no complete model-form field audit evidence | Medium | Audit every form's explicit fields and test role/branch/status tampering. |
| 11.7.10 | Clickjacking, open redirect, brute force and host-header protections | Partial | Frame/referrer/nosniff settings and Axes are configured; no complete malicious-next/host/CSRF test matrix | Medium | Add explicit redirect, host, rate-limit and security-header tests. |
| 11.7.11 | Secret handling, error disclosure, sensitive-data logging and database least privilege | Partial | `.env` is ignored/not tracked; audit redaction tests and runtime-role SQL exist; custom logging/error-page controls are incomplete | Medium | Add error/logging configuration and sensitive-data regression tests. |
| 11.7.12 | Dependency scanning, backups and restore testing | Partial | Current Bandit and pip-audit pass; encrypted backup/restore workflow is configured but has not run in this environment | Medium | Run the encrypted scratch restore in CI. |
| 11.8.1 | Remove committed database credentials and consolidate ORM | Done | `ERP/settings.py` reads environment and uses Django ORM/migrations; detect-secrets scans current files and the full current-branch history with no unreviewed finding. | Low | Retain the pinned scanner and reviewed baseline. |
| 11.8.2 | Remove public `/media/` access and protect private personal files | Partial | Private-file views and upload checks exist, but storage root and download authorization tests need hardening | High | Complete the controls in 11.7.6. |
| 11.8.3 | Restrict staff bypass; superuser-only bypass | Partial | Superuser bypass exists; the explicit `is_staff` denial test remains to be identified. Production MFA is enforced for all users. | Medium | Add an explicit staff-only denial test. |
| 11.8.4 | Default-deny unclassified routes | Partial | App route tests exist; framework routes are not all classified | High | Complete global route-classification coverage. |
| 11.8.5 | POST-only delete routes with CSRF and audit | Partial | POST-only and audit tests exist; CSRF enforcement test is missing | High | Add CSRF rejection tests to the route matrix. |
| 11.8.6 | Retire SQLAlchemy/Alembic and use Django migrations | Done | `ERP/` and `core/` use Django ORM/migrations; no production raw SQL/SQLAlchemy use found | Low | Keep historical artifacts clearly marked retired. |
| 11.8.7 | Brute-force protection | Partial | Axes configured; lockout audit test exists, but enforcement test and rate limits for reset/export are absent | Medium | Add lockout and abuse-limit enforcement coverage. |
| 11.8.8 | Production configuration baseline | Partial | Production-like `check --deploy` passes with a temporary validation key; production DB TLS defaults to `require`, while development/test settings remain relaxed. A live TLS handshake and host environment validation remain open. | High | Verify deployed host configuration and PostgreSQL TLS. |
| 11.8.9 | Password policy and forced change | Partial | Argon2/validators exist; forced password change and password history/expiry are absent | Medium | Implement and test the missing policy controls. |
| 11.8.10 | Ignore database files, virtual environments and secrets (reviewed history) | Done | `.gitignore` excludes local environment/database files and `.env` is not tracked; the reviewed detect-secrets baseline and current branch-history scan pass. | Low | Keep ignored local files out of commits and maintain the scanner baseline. |
| 11.8.11 | Self-host scripts, remove inline scripts and enforce CSP | Done | Vendors are pinned and self-hosted; page scripts moved to `static/js/`; CSP is active and enforced by `core/common/tests.py` | Medium | Preserve the CSP and template regression tests. |
| 11.8.12 | Full audit trail, not only created/updated columns (covered scope) | Done | `core/audit/`; audit screens, trigger and mutation tests | Medium | Expand producers and retention/archival. |
| 11.8.13 | Soft deletion, uniqueness and list filtering | Partial | Branch soft-delete and status tests exist; complete conditional uniqueness evidence not established | Low | Add inactive-code reuse and filtered-list tests. |
| 11.9.1 | Private files outside web root, authorized/branch-scoped streaming | Partial | `core/branch/views.py`; reviewer found default path inside `BASE_DIR` and no full download denial test | High | Require and validate a dedicated external root, then cover access denial. |
| 11.9.2 | File signature, size, allowed type and image re-encoding on tested upload paths | Done | `core/common/upload_validation.py`; `core/branch/tests.py` signature/upload tests | Medium | Add image metadata/re-encoding tests and maintain limits. |
| 11.9.3 | UUID filenames, safe disposition, nosniff and audited KYC downloads | Partial | Download view sets safe headers; complete randomized filename and KYC-download audit evidence is not established | Medium | Add filename/header/audit tests for both file types. |
| 11.10.1 | Atomic posting, locking, idempotency and balanced journals (tested workflows) | Done | Loan/savings/collection concurrency/idempotency and rollback tests; PostgreSQL immutability migration | Medium | Preserve combined transaction and rollback tests for new posting sources. |
| 11.10.2 | Immutable ledger, maker-checker, period lock and day-close serialization | Partial | Runtime-role and day-end tests pass; accounting fiscal close and full maker-checker coverage remain | High | Complete close controls and test each sensitive action's maker/checker path. |
| 11.10.3 | Scheduled reconciliation alarms and audited capped report exports | Partial | Audited/capped report export tests pass; reconciliation alarm scheduler is not evidenced | Medium | Add monitored reconciliation jobs and failure events. |
| 12.1 | Branch hierarchy, accessible subtree and extra grants (covered hierarchy) | Done | `core/branch/`; hierarchy path, branch move and explicit access tests | Medium | Continue testing concurrent moves and grants. |
| 12.2.1 | Branch-owned models use scoped manager that fails closed outside request context | Partial | `core/common/managers.py`; `test_scoped_manager_fails_closed_without_a_request_user`; no complete model inventory | High | Audit every branch-owned model and assert scoped/unscoped manager policy. |
| 12.2.2 | Request context is set and cleared safely | Partial | `core/branch/middleware.py`; no dedicated async/thread cleanup acceptance test identified | Medium | Add context reset tests for exceptions and concurrent requests. |
| 12.2.3 | Create/update/forms validate branch and reject forged branch values | Partial | Branch/report/import forged-ID tests; complete coverage across all forms is not established | High | Add branch-tampering tests to every branch-owned mutation. |
| 12.2.4 | Foreign-key details, reports, exports, grids and downloads remain scoped | Partial | Report, loan, import and notification branch tests pass; broader member/file/detail coverage is incomplete | High | Complete cross-module forged-ID and download coverage. |
| 13.1 | Authentication, data changes, financial actions, approvals, admin, sensitive reads and system events are recorded | Partial | `core/audit/`; request/job/integration producers exist; no exhaustive event-by-event acceptance table | High | Add event matrix tests for all listed action families. |
| 13.2 | Audit record captures actor, role, branch, action, entity, before/after, request source and correlation | Partial | Audit models/context/services exist; full field population and no-PII tests cover selected cases | Medium | Add required-field assertions for each event producer. |
| 13.3 | Audit writes share transaction; failed mutations roll back; append-only database protection on covered paths | Done | `core/audit/middleware.py`, PostgreSQL trigger migration; rollback and trigger tests | Medium | Extend explicit service/bulk-operation cases. |
| 13.4 | Searchable logs/trails/events/dashboard and compliance reports (implemented screens) | Done | Audit and compliance report permission/branch tests in `core/audit/tests.py` and `core/reports/tests.py` | Low | Add retention and unusual-activity evidence. |
| 14.1 | Stable URLs/names, GET reads, POST mutations, Decimal JSON, optimistic locking and idempotency | Partial | Route/mutation helpers and financial services exist; version conflict and idempotency are covered in selected workflows | Medium | Audit all routes and ensure every documented mutation uses the standard response contract. |
| 14.2 | JSON success/error and jqGrid paging/sorting/filter response envelopes for covered endpoints | Done | `core/common/popup.py`, report tests, `test_popup_save_uses_standard_json_envelope_for_success_and_validation` | Low | Keep schema tests for new endpoints. |
| 14.3 | AJAX fragments, CSRF, validation, popup behavior and no iframe | Partial | Popup views/tests and CSRF header exist; unsaved-change and all browser behavior lack E2E evidence | Medium | Add Playwright/browser acceptance tests. |
| 14.4 | Correct 200/302/400/401/403/404/405/409/422/429/500 behavior | Partial | Tests cover 403/405/validation; complete standardized status mapping and AJAX expiry/error flows are not evidenced | Medium | Add a route-level status/error contract suite. |
| 14.5 | Route catalog matches all implemented routes and classes | Partial | `ERP/urls.py` and app URL modules contain substantially more routes than the short “Implemented today” table | Medium | Regenerate the catalog from the URL resolver and label every route. |
| 15.1 | BigAutoField, audit columns, soft delete, optimistic locking, Decimal, UTC and constraints | Partial | Models/migrations implement many conventions; no full schema-wide compliance scan/test | Medium | Add schema assertions for all money and branch-owned models. |
| 15.2 | Existing-tables inventory is accurate | Partial | README table lists only a subset of current tables/apps | Low | Refresh table from current migrations/models. |
| 15.3 | Target table/module inventory matches implemented models | Partial | Multiple target entities exist; some listed target models remain absent or consolidated differently | Medium | Separate implemented schema from planned schema and link model classes. |
| 15.4 | Core ER relationships are accurate | Partial | Model relations exist, but diagram includes target entities not fully implemented and mismatched names | Medium | Regenerate ER diagram from actual model relationships. |
| 15.5 | Required indexes, uniqueness and status constraints | Partial | Migrations contain selected constraints; complete requirement-by-requirement schema evidence not collected | High | Audit every listed constraint/index and add missing migrations/tests. |
| 15.6 | Django-only migration process; no manual production schema edits | Partial | Django migrations and reviewed SQL scripts exist; legacy instructions remain in README | Medium | Retire obsolete scripts and document tested backup/migration rollout. |
| 16.1 | Shared layout, permission-aware navigation, notification bell, self-hosted vendors | Partial | `templates/base.html`, notification context and pinned local assets under `static/vendor/`; permission-aware layout remains implemented, while full browser behavior is not covered | Medium | Add browser-level navigation and notification coverage. |
| 16.2 | CSRF AJAX, idle warning, error mapping and safe text insertion | Partial | `static/js/script.js` and `static/js/popup.js`; CSRF header exists, but no session absolute limit and no full AJAX error tests | Medium | Add browser tests and absolute expiry. |
| 16.3 | Popup open/close, validation, double-submit guard, accessibility and frame denial | Partial | Shared AJAX fragment implementation and popup tests; unsaved changes and responsive behavior lack E2E evidence | Medium | Add browser interaction tests. |
| 16.4 | Standardized five-second toast behavior and safe text rendering | Partial | Shared toast script and template; toast cap/deduplication and full browser timing are not test-proven | Low | Add DOM-level tests for escaping, deduplication and timing. |
| 16.5 | White/dark-blue theme and WCAG AA contrast | Partial | `static/css/style.css`; no contrast audit or accessibility test evidence | Low | Measure contrast and add accessible-theme checks. |
| 16.6 | jqGrid server paging, sorting, filtering, totals and escaped cells | Partial | Report/savings/loan/collection grids use `autoencode`; branch grid fixed and regression-tested; no browser test across every grid | Medium | Assert encoding in every grid and add XSS browser tests. |
| 16.7 | Permission-aware menu and action buttons | Partial | RBAC template tags and context processors exist; complete per-action UI matrix is not tested | Medium | Add route-permission visibility tests for every module. |
| 17.1 | Success/error feedback uses top-middle five-second toasts for saves, deletes, approvals and failures | Partial | Shared toast template/script exists; complete browser timing and all-action coverage is absent | Low | Add browser assertions for placement, duration and every action outcome. |
| 17.2 | Popup create/edit forms have required fields, hints, trimmed input and numeric bounds | Partial | Shared popup implementation and server validation exist; all field-level UX rules are not covered | Low | Add form-specific validation and accessibility tests. |
| 17.3 | Destructive actions name the record, confirm, and request a reason where required | Partial | Confirmation markup and reason fields exist in selected flows; complete module coverage is absent | Medium | Test each destructive action and audit reason. |
| 17.4 | Buttons show loading state, prevent repeats and respect permissions | Partial | Popup saves disable the submit button; no complete action-button matrix | Low | Add double-submit and permission-visibility browser tests. |
| 17.5 | Tables provide server paging/sorting/filtering, sticky headers, counts, chooser, empty state and aligned numbers | Partial | jqGrid server paging/report totals exist; sticky headers, column chooser and all empty states are not evidenced | Low | Complete the missing table behaviors. |
| 17.6 | Search is debounced, exposes active filters and supports one-click clearing | Partial | Report filters exist; debounce and clear behavior are not consistently tested | Low | Add browser tests for search controls. |
| 17.7 | Report index, columns/totals and Excel/PDF exports share one definition for registered reports | Done | `core/reports/registry.py`; permission/export registry tests | Low | Preserve registry parity tests. |
| 17.8 | Status tags include text and do not rely on color alone | Partial | Status labels exist in selected grids; no whole-application accessibility test | Low | Audit status components and add rendering checks. |
| 17.9 | Tables/cards use skeleton loading states | Missing | No skeleton coverage identified | Low | Add only if approved as a UX enhancement. |
| 17.10 | Errors show friendly text and trace/request ID with dedicated 403/404 pages | Partial | Request IDs and access-denied handling exist; custom error templates/logging remain unverified | Medium | Add error-page and correlation-ID tests. |
| 17.11 | Currency and western/Indian grouping plus configured date formats | Partial | User formatting helpers exist; broad locale/print-format coverage is incomplete | Low | Add formatting boundary tests. |
| 17.12 | UTC storage and organization-time display | Partial | `USE_TZ` and timezone settings exist; end-to-end business-timezone coverage is incomplete | Medium | Add daylight/timezone boundary tests. |
| 17.13 | Logical keyboard order, Enter/Esc behavior and visible focus | Partial | Bootstrap controls provide some behavior; no keyboard accessibility suite | Low | Add keyboard-focused browser tests. |
| 17.14 | Tablet usability and small-screen collection UI | Partial | Responsive CSS exists; no tablet/collection screen acceptance evidence | Medium | Run and record responsive tests on supported viewports. |
| 17.15 | Print-friendly collection sheets, receipts, statements and vouchers | Partial | Some print/export routes exist; print stylesheet coverage is incomplete | Low | Add print preview acceptance checks. |
| 17.16 | Breadcrumbs, active menu, collapsible navigation and branch switcher | Partial | Navigation context and branch switcher exist; responsive/menu matrix is incomplete | Low | Add permission and viewport tests. |
| 17.17 | Idle warning and return to original page after login | Partial | Idle plus absolute expiry and safe login challenge URLs exist; no browser warning and current PostgreSQL tests are unrun | Medium | Run the deadline tests and add browser warning/return coverage. |
| 17.18 | Input labels, ARIA and WCAG 2.1 AA contrast | Partial | Django form labels and Bootstrap semantics exist; no WCAG audit or automated accessibility test | Medium | Run an accessibility audit and fix measured violations. |
| 17.19 | No double submits, unsaved-change warning and optimistic-lock conflict UX | Partial | Popup submit disables while saving and version conflict support exists; unsaved-change browser behavior is not verified | Medium | Add browser tests for each safety behavior. |
| 17.20 | Selected language changes UI and translation catalogs are complete | Partial | Language context applies; catalogs and hard-coded strings remain incomplete | Low | Complete catalogs and translation coverage. |
| 17.21 | Notification inbox and imports follow per-user/branch/maker-checker standards for implemented workflows | Done | Notification/import tests cited under 7.11.d–e | Low | Maintain route, scope and checker tests. |
| 18.1 | Python/PostgreSQL/Git/Redis prerequisites (documentation-only requirement) | Done | README section 18.1 | Low | None. |
| 18.2 | Clone/install/db/env/migrate/superuser/seed/run steps are executable and accurate | Partial | README section 18.2; repository hosting and license ownership are unassigned, and `seed_defaults` is marked planned | Medium | Have the project owner supply repository/license details and validate only the documented setup commands. |
| 18.3 | Default URL listing covers current routes | Partial | README route table is explicitly a short subset; section 14.5 catalog is stale | Low | Generate complete current route listing. |
| 18.4 | Documented commands exist and are reproducible | Partial | Several commands are configured; production `check --deploy` passes with production-like settings, but `black` and some planned commands are not established | Low | Verify every listed command in CI or label it optional/planned. |
| 19.1 | Secrets/configuration supplied through environment and documented variables | Partial | `ERP/settings.py` enforces TLS modes and `.env.production.example` lists deployment inputs; no live CA-verified PostgreSQL handshake | High | Validate TLS against the deployed PostgreSQL certificate and secret store. |
| 19.2 | Database-backed settings take effect immediately and are audited on implemented screens | Done | `core/configuration/services.py`; settings validation/audit tests in `core/configuration/tests.py` | Low | Keep regression coverage for new settings. |
| 20.1 | PostgreSQL integration test suite with zero skips/errors | Partial | Historical pre-continuation baseline: 1,693 passed/278 subtests, zero skips/errors. Current full run is blocked because local PostgreSQL has no usable `piyash` role/test credentials | High | Run the complete updated suite against the CI PostgreSQL service and retain zero skips/errors. |
| 20.2 | Route classification, login redirect, permissions, POST-only and CSRF matrix | Partial | Route permissions and method tests exist; explicit CSRF rejection and every-framework-route classification are missing | High | Complete the coverage described in section 11.3. |
| 20.3 | Private files, branch isolation, hierarchy and forged-ID tests | Partial | X-Accel private-media responses and branch-scoped paths are implemented; download authorization/branch tests remain incomplete | High | Run/add anonymous, permission and cross-branch download tests. |
| 20.4 | Password, session, loan, allocation, ledger, immutability, concurrency, idempotency and audit tests | Done | Current PostgreSQL suite passes, including MFA, ledger, runtime-role, concurrency, idempotency and audit tests. Broader operational acceptance remains. | Medium | Preserve the regression suite and close remaining operational gaps. |
| 20.5 | Notification and import tests for implemented scope | Done | `core/notifications/tests.py`, `core/bulk_imports/tests.py`; all included in final suite | Low | Keep malicious-file and retry tests on PostgreSQL CI. |
| 20.6 | Playwright end-to-end coverage | Missing | No Playwright suite/workflow found | Medium | Add browser-level smoke tests for login, popup, reports and notification workflows. |
| 20.7 | CI runs full suite and requested scans | Partial | Local full PostgreSQL pytest, Ruff, Bandit, pip-audit and deploy check pass; Gitleaks/restore and hosted workflow execution remain unverified | Medium | Run hosted CI and address any failures before approval. |
| 21.1 | Development/UAT/production environment separation | Partial | Environment-based settings exist; no UAT deployment evidence | Medium | Define and test environment promotion and secret separation. |
| 21.2 | HTTPS proxy, Gunicorn, PostgreSQL, shared Redis and private media topology | Partial | systemd, Nginx and host runbook configure the target topology; no host syntax/runtime or live acceptance evidence | High | Validate deployment configuration and smoke-test topology on Ubuntu. |
| 21.3 | Linux systemd reference deployment | Partial | Gunicorn/Celery/backup units, Nginx site, release/rollback scripts and encrypted-backup timer are present; systemd unit parsing completed but host paths, Nginx, release/rollback and startup remain unvalidated | Low | Validate systemd/Nginx config and exercise first deploy and rollback on test. |
| 21.4 | CI/CD gates and deployment approval/migration process | Partial | Workflow gates Linux test deployment behind the GitHub Environment; actual reviewers and runner are external, and production deploy is intentionally absent | Medium | Configure the environment and exercise approval-gated test deployment. |
| 21.5.a | Public health endpoint for liveness/readiness | Partial | `/health/` checks database and cache and returns status only; health dependency tests pass in the full PostgreSQL run, but Ubuntu service health behavior is unverified | Medium | Validate health behavior in the installed deployment. |
| 21.5.b | Structured logs include request ID and exclude secrets/personal identifiers | Partial | JSON formatter, request IDs and redaction tests pass in the full PostgreSQL run; deployed log review remains pending | Medium | Validate deployed logs do not expose sensitive values. |
| 21.5.c | Monitoring and alerts cover failures, jobs, lockouts, disk and certificates | Missing | No operational monitoring/alert configuration found | Medium | Define alerts and verify delivery in staging. |
| 21.5.d | Encrypted backups, frequent log backups and regular restore tests | Partial | age-encrypted `pg_dump` and private-media scripts, a systemd timer and a scratch restore CI test are configured; no current CI execution evidence or WAL/PITR automation exists | High | Run the restore workflow and define point-in-time recovery requirements. |
| 21.5.e | Secret rotation | Partial | `docs/DEPLOYMENT.md` documents the rotation sequence; no rotation exercise or host evidence exists | Medium | Exercise the documented rotation procedure. |
| 21.5.f | Dependency/security updates are applied promptly | Partial | Pinned dependencies and pip-audit exist; update cadence/process not evidenced | Medium | Define update ownership and cadence. |
| 21.5.g | Production server/database access is named, restricted and logged | Missing | No production access-control evidence found | High | Establish named least-privilege access and audit it. |
| 21.5.h | Table-specific retention periods are defined | Missing | Retention is described as configurable but no policy or archival process exists | Medium | Approve jurisdictional retention schedule and implement it. |
| 21.5.i | Incident response is documented | Partial | `docs/DEPLOYMENT.md` includes an incident checklist; no exercise or organization-specific contacts/escalation data | Medium | Adapt and exercise the incident procedure. |
| 21.5.j | Support can locate errors by request ID | Partial | Request IDs exist; support operations are not evidenced | Low | Document support lookup workflow. |
| 22.1 | Typical list/form requests meet 500 ms p95 and large jobs show progress/download | Missing | No load/performance or background-export progress test | Medium | Measure p95 and implement/approve thresholds before go-live. |
| 22.2 | System scales to hundreds of thousands of members and millions of transactions | Missing | No production-scale load test | High | Run representative scale tests and tune indexes/queries. |
| 22.3 | Optimistic locking and row locks prevent concurrent lost updates/overdraw | Partial | Savings/loan concurrency tests exist; generic edit 409 coverage is incomplete | Medium | Add concurrent-editor tests across editable modules. |
| 22.4 | Business-hours availability and planned maintenance | Missing | No SLO/availability evidence | Medium | Set service targets and maintenance process. |
| 22.5 | Daily backup, log backup and tested recovery | Partial | Encrypted DB/private-media scripts and a CI round-trip test are configured; no successful run, PITR/WAL coverage or cadence evidence | High | Run the restore workflow and document recovery targets/cadence. |
| 22.6 | Repayment, schedule, ledger and audit commit/fail atomically for tested financial workflows | Done | Loan/savings/collection rollback, idempotency and audit tests cited above | Medium | Extend the same assertion to each posting source. |
| 22.7 | Security meets section 11 controls | Partial | See section 11.7–11.8 review | High | Close the outstanding High-risk conformance gaps before production. |
| 22.8 | Latest two Chrome, Edge, Firefox and Safari versions | Missing | No cross-browser test matrix found | Low | Test and record the supported browser matrix. |
| 22.9 | WCAG 2.1 AA accessibility | Missing | No accessibility audit evidence | Medium | Run an accessibility audit and fix findings. |
| 22.10 | Translation-ready UI, Unicode and English-first support | Partial | Unicode/Django language context exist; complete catalogs and string extraction remain | Low | Complete translation catalogs. |
| 22.11 | Thin views, service layer, type hints and maintainable conventions | Partial | Services exist; Ruff passes; type-hint/architecture compliance is not globally verified | Medium | Add focused static checks and module-level review. |
| 23.0 | Phase 0 platform | Done | Dashboard, login, branch CRUD, RBAC and popup tests in `core/accounts/tests.py` and `core/branch/tests.py` | Low | None for stated phase scope. |
| 23.1 | Phase 1 security and foundation | Partial | ORM consolidation, environment config, Argon2/Axes, route middleware, CSP, absolute session limit, TLS downgrade rejection and production MFA enforcement are implemented; broader platform gaps remain. | High | Close the remaining coverage gaps listed in this report. |
| 23.2 | Phase 2 organization and members | Partial | Hierarchy, centers/groups, staff, member/KYC functionality and tests in `core/branch/`; full lifecycle/isolation evidence remains | High | Close rows 7.2–7.3 and 12. |
| 23.3 | Phase 3 accounting core | Partial | Accounts, journals, postings and trial balance in `core/accounting/`; fiscal close/drill-down/reconciliation remain | High | Close rows 7.7 and 9. |
| 23.4 | Phase 4 savings | Partial | Products, accounts, transactions, interest and postings tested in `core/savings/`; scheduled automation/transfers remain | Medium | Close row 7.4.c when operationally approved. |
| 23.5 | Phase 5 loans | Done | README section 7.5 lists PostgreSQL evidence for approved Phase 5 scope | Low | None for approved scope. |
| 23.6 | Phase 6 collections | Done | `core/collections/tests.py` covers workflow, reports, isolation and checker reversal | Low | None for tested phase scope. |
| 23.7 | Phase 7 reporting and control | Done | Reports, dashboards, day-end, notifications, imports, settings and audit tests are cited in section 7 | Low | None for implemented scope; keep known partials visible. |
| 23.8 | Phase 8 hardening and go-live | Partial | Hardening/deployment artifacts are present; Linux deployment, backup-restore and operational acceptance are unverified; independent penetration/load tests, UAT, training and rollout remain | High | Complete all technical and operational gates before go-live approval. |
| 24.1 | Branching, commits, reviews, Ruff/Black, typing, thin views, explicit forms, Decimal and migrations conventions | Partial | Ruff passes; existing code has documented legacy/style gaps and Black/type-check gates are not in quality workflow | Medium | Adopt the convention gates incrementally without unrelated cleanup. |
| 24.2 | Secrets hygiene and documentation updates for this review | Done | `.env` is ignored and not tracked; README/report updated; the reviewed detect-secrets baseline and full current-branch history scan pass. | Low | Keep the baseline audited as files change. |
| 24.3 | Definition of done: routes, CSRF, branch isolation, UX, transaction, audit, tests and docs | Partial | Some requirements have strong tests; outstanding coverage is itemized above | High | Use this matrix as the release checklist and close every High-risk Partial/Missing row. |
| 25.1 | Glossary defines domain terms (documentation-only requirement) | Done | README section 25 | Low | Keep terminology aligned with actual domain models. |
| 26.1 | License, maintainers, support and private security-report contact are set | Missing | README section 26 records these project-owner details as unassigned | Medium | Set license, owner and private vulnerability-reporting contact before public distribution. |

## Security control review: sections 11.7–11.8

The detailed review used ASVS Level 2-style checks and the same status values as the conformance matrix: `Done`, `Partial`, or `Missing`.

| Control | Status | Evidence and test evidence | Risk / one-line fix |
|---|---|---|---|
| Default deny, route classification and superuser bypass | Partial | `core/accounts/middleware.py:44-66`; `core/accounts/tests.py` route tests. The classifier covers named application routes but does not prove every framework/admin route; superusers bypass at lines 54–55. | High — classify all routes and test `is_staff` denial plus explicit superuser protections. |
| POST-only mutations and CSRF, including AJAX | Partial | `ERP/settings.py:71-85`, `static/js/script.js:1-7`, `static/js/popup.js:157-165`; method tests cover selected app routes; explicit CSRF rejection tests absent. | High — enforce CSRF in tests and cover every mutation/AJAX action. |
| CSP, self-hosted vendors, inline scripts, security headers | Done | `core/common/middleware.py`, `ERP/settings.py`, `package.json` and local `static/vendor/`; inline page scripts moved to `static/js/`; template/CSP regression tests. `style-src` still permits inline styles for legacy attributes. | Resolved for scripts and external assets; migrate inline styles later to remove the remaining style exception. |
| Password reset, forced change and lockout | Partial | Argon2/Axes and production MFA are implemented; password reset/forced change remain absent. | Medium — implement the separately planned password flows. |
| Idle and absolute session lifetime | Done | Middleware and login signal enforce idle and absolute expiry; controlled-clock tests pass in the full PostgreSQL run. | Low — retain the timeout regressions. |
| Private media and upload validation | Partial | `core/common/private_media.py` uses internal X-Accel; branch and configuration views use it; Nginx has an internal media location; authorization/download tests remain incomplete. | High — run anonymous, permission and branch-denial tests. |
| Template escaping and jqGrid cell encoding | Partial | Source regressions scan templates/Python and JavaScript markup sinks; every first-party jqGrid is checked for `autoencode: true`. PostgreSQL stored-payload tests cover branch/member/KYC/product/collection/report examples including grids, popups and exports. The full field-by-field browser matrix remains open. | Medium — complete remaining field-specific browser coverage before claiming exhaustive XSS verification. |
| Raw SQL usage | Done | Reviewer found no production cursor/raw-SQL execution in `core/` or `ERP/`; cursor use is in tests. | Low — continue bound-parameter review for any future raw SQL. |
| Secrets in repository history | Done | `.env` is ignored and not tracked; detect-secrets baseline audit and full current-branch history scan pass. | Low — retain the pinned CI scan. |
| DEBUG, ALLOWED_HOSTS, SECRET_KEY strength / W009 | Partial | Production-like `check --deploy` with a generated strong key and explicit host passed. Local `.env` check warned W009, DEBUG, HSTS, SSL redirect and secure cookies; no secret value is reproduced here. | Medium — replace the local weak key and run deploy checks using production settings; validate key strength at startup. |
| Error handling, logging and configuration | Partial | JSON request-ID logs and redaction tests are implemented; generic error pages, current test evidence and external log review remain. | Medium — run redaction tests and validate deployed logs. |
| Clickjacking, open redirect, brute force and host header | Partial | Security headers and Axes are configured; safe redirect use exists in code, but no complete control test matrix was found. | Medium — add negative tests for hostile `next`, unexpected hosts, and rate limits. |
| Mass assignment and IDOR | Partial | Explicit forms and branch-scoped queries/tests exist; no comprehensive form-field and object-lookup audit evidence. | Medium — verify every form allowlist and forged-ID route. |
| Database runtime privilege and TLS | Partial | PostgreSQL tests verify production TLS downgrade rejection and relaxed test settings; a fresh scratch database migrated successfully. Production TLS handshake and owner/runtime/grant privilege verification remain unperformed. | Medium — validate TLS handshake and runtime grants in deployment CI. |
| Dependencies and supply chain | Partial | Current local `pip-audit` reports no known vulnerable dependencies and Bandit found no issues in `core` and `ERP`; Gitleaks and hosted CI remain unverified. | Medium — retain CI gates and verify a hosted run. |
| Backups, restore and operational monitoring | Partial | age-encrypted backup/restore scripts and CI round-trip are configured; run evidence, WAL/PITR, monitoring and alerts remain missing. | High for go-live readiness — run restore CI and define recovery/monitoring operations. |

### Section 11.8 baseline gap disposition

| # | Original gap | Current status | Evidence / remaining action |
|---|---|---|---|
| 1 | Hardcoded database credentials and duplicate ORM configuration | Done | Django PostgreSQL settings read environment variables; `.env` is ignored/not tracked. detect-secrets reports no unreviewed current-file or branch-history finding. |
| 2 | Public `/media/` access | Partial | Scoped download views and internal Nginx X-Accel are implemented; add/run download authorization tests. |
| 3 | `is_staff` bypass | Partial | Superuser-only bypass remains; explicit staff-only denial test remains. Production MFA is enforced for all users. |
| 4 | Unclassified route behavior | Partial | Default deny exists; complete framework/admin route classification. |
| 5 | GET delete/mutation routes | Partial | POST-only tests exist; add explicit CSRF enforcement matrix. |
| 6 | SQLAlchemy/Alembic alongside Django ORM | Done | Django ORM/migrations are used; no production raw SQL found. |
| 7 | Brute-force protection | Partial | Axes protects password login; Nginx limits and deployed behavior remain unverified. |
| 8 | Production settings and deploy check | Partial | Production TLS rejection tests and `check --deploy` pass; a live PostgreSQL TLS handshake remains unverified. |
| 9 | Password policy/forced change | Partial | Argon2/validators exist; forced change/history/expiry remain absent. |
| 10 | Committed database files, virtualenv or secrets | Done | `.env` is untracked and ignored; no tracked database file was found, and detect-secrets current-file/history scans pass. |
| 11 | CDN assets, inline scripts and missing CSP | Done | Vendor assets are self-hosted and pinned; inline scripts are absent; CSP policy and regression tests are active. |
| 12 | Inadequate audit trail (implemented producers) | Done | Append-only audit log and route/job/integration producers; retention and exhaustive event coverage remain. |
| 13 | Branch soft-delete uniqueness/list behavior | Partial | Soft delete exists; add conditional uniqueness and inactive-code reuse evidence. |

No Critical security findings were identified.

## High findings and remediation

| Severity | Finding | Status | Evidence |
|---|---|---|---|
| High | Stored XSS in branch jqGrid data cells | Done | `static/js/branch-grid.js` sets `autoencode: true`; the prior PostgreSQL regression `BranchIsolationRemainderTests.test_branch_grid_autoencodes_untrusted_cells` passes. Broader stored-payload coverage across all editable fields/pages remains Partial and is not included in this finding's closure claim. |

## Medium and Low findings — proposed order

1. **Medium — XSS coverage completeness.** The branch-grid issue and representative stored payload paths are covered; extend to every editable text field/page in browser or equivalent tests.
2. **Medium — Private-media authorization.** PostgreSQL tests now cover anonymous, insufficient-permission and cross-branch denial plus audited private streams; provider-side bucket ACL and public-listing policy still require live infrastructure validation.
3. **Medium — Deployment validation.** systemd/Nginx configuration, Linux release switch and startup smoke tests remain unverified; the isolated production-like `check --deploy` passes with MFA enforced.
4. **Medium — Backup/restore operations.** Run the age-encrypted scratch restore CI test; define backup cadence and point-in-time recovery requirements.
5. **Medium — Monitoring, access, retention and incident readiness.** These remain operator/go-live requirements documented in the runbook, not configured/verified infrastructure.
6. **Medium — CSRF, route classification, password reset/forced change and branch/object-level test gaps.** Close the remaining Partial rows in order of data sensitivity.
7. **Low — CSP inline-style allowance.** `style-src` retains `'unsafe-inline'` for existing template styles; move those declarations to static CSS and remove the exception.
8. **Low — CI approval configuration.** Configure required reviewers on the `test` GitHub Environment and provision the `self-hosted,test` runner; the workflow file alone does not enforce repository settings.

## Validation results

Historical pre-MFA results are retained below. The latest B1 close-out results
are current for this branch; hosted infrastructure and operational validation
remain listed separately where unavailable.

| Check | Result |
|---|---|
| PostgreSQL full suite (before MFA removal) | **Historical PASS** — `pytest -q --tb=short --strict-config --strict-markers`: 1,762 passed, 284 subtests passed, zero failures/errors/skips, 255.10s. This does not validate the current code or migration. |
| Targeted loan opening import | **PASS** — 16 tests and 11 subtests passed in `core/bulk_imports/tests.py`; includes golden schedule/PAR/reconciliation, branch isolation, maker-checker audit, repeat approval and rollback on a late failure. |
| Targeted stored collection-reason regression | **PASS** — 1 passed; the persisted `<script>`/quote payload is escaped on collection detail and print pages. |
| MFA removal focused regression (historical) | **PARTIAL at that checkpoint** — 8 database-independent tests passed (5 tests deselected; 3 subtests passed), including static XSS checks, favicon behavior and TLS setting checks. Direct-login tests and PostgreSQL migration execution were not run at that time; see the current full-suite result below. |
| Current Ruff | **PASS** — `ruff check .` passed. |
| Current `git diff --check` | **PASS** — no whitespace errors. |
| Ledger migration safety | **PASS** — empty and populated PostgreSQL migration tests, reverse migration checks, financial report/reconciliation snapshots and journal count/total comparisons pass in `core/collections/tests.py`. |
| Full PostgreSQL suite | **PASS** — `pytest -q --tb=long --color=no --strict-config --strict-markers`: 1,809 passed, 312 subtests passed, zero failures/errors/skips (358.04s). |
| Stored-XSS matrix | **PASS** — 9 tests passed; the remaining 212 tests were deselected by the focused selector. |
| Route audit coverage | **PASS** — the audit route-mutation matrix passed 1,436 cases. |
| UI convention render check (historical) | **Historical PASS with coverage gap** — 7 tests passed; 31 object-dependent or non-HTML routes then required fixtures. Current coverage is documented above: 154 pages rendered, zero needing fixtures. |
| Playwright smoke | **PASS** — `npm run test:e2e:layout`: 1 browser test passed across the two desktop viewports and navigation checks. |
| Private storage | **PASS** — 11 focused tests and 2 subtests passed for upload validation, branch/auth controls, audited downloads, local photo/KYC flows and storage configuration. |
| Current Ruff and Bandit | **PASS** — Ruff passed; Bandit reported no issues in 25,129 scanned lines (ignored local settings excluded). |
| pip-audit | **PASS** — no known vulnerabilities found. |
| Production `check --deploy` (historical) | **BLOCKED at that checkpoint** — the fail-closed MFA guard was not configured then. Current isolated production-like check passes, as recorded above. |
| Ubuntu deployment configuration | **PARTIAL** — `systemd-analyze verify` reported missing host `ExecStart` paths and returned nonzero; Nginx is unavailable, and release/rollback execution and startup smoke tests were not run on Ubuntu. |
| Encrypted restore CI test | **NOT RUN** — local `age`/`age-keygen` are missing; PostgreSQL client utilities are available, and the scratch-database restore step remains configured in CI with no current hosted execution evidence. |
| Shell syntax and `git diff --check` | **PASS** — release, rollback, certificate, environment installer, backup and restore scripts passed `bash -n`; `git diff --check` passed after the close-out edits. |
| Gitleaks | **NOT RUN** — executable is unavailable locally; detect-secrets is the pinned current-file and history scanner instead. |

## Code present but not accurately mapped in the README

- The project tree in section 6.3 omits or calls Planned several existing packages: `core/accounting/`, `core/audit/`, `core/bulk_imports/`, `core/collections/`, `core/configuration/`, `core/loans/`, `core/notifications/`, `core/reports/` and `core/savings/`.
- The tree lists `core/members/` as Planned, but member models, forms, services and routes currently live in `core/branch/`.
- The actual non-Celery job entry points (`core/notifications/management/commands/dispatch_notifications.py`, `core/savings/management/commands/post_savings_interest.py`, and `mark_savings_dormant.py`) are not shown in the project tree; notification cron is described elsewhere.
- The test settings module (`ERP/test_settings.py`), shared upload/popup helpers (`core/common/`) and CI role scripts are implementation artifacts not shown in the structure tree.
- README topology diagrams show Celery workers, while the implemented notification runner is a management command invoked by cron. Keep the diagram consistent with the deployed architecture.

## Recommendation

The branch-grid stored-XSS issue remains fixed and is included in the current focused XSS matrix and full PostgreSQL run. Production MFA and ledger migrations pass the current regression suite. This does not constitute overall B1 approval: live bucket/IAM, Linux host validation, encrypted restore execution, hosted CI configuration, independent security review and operational acceptance remain open. No go-live approval is implied.
