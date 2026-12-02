# Remittance Module Specification

**App:** `remittance` (`RemittanceConfig`)  
**Mount:** `/remittance/`  
**Companions:** `../TRANSACTIONS/transactions_spec.md`, `../FINANCE/finance_spec.md`, `AGENTS.md` §3  
**Source of truth:** Live Django code

| Label | Meaning |
|-------|---------|
| **Current** | Implemented |
| **Planned (AGENTS.md)** | Constitution aspirations |
| **Recommended** | Future improvements |

---

## 1. Purpose and responsibilities

Own **retain/remit policies**, hierarchy **settlement batches**, and the church **welfare** fund (contributions, assistance cases, member ledger). Offering credit splits at collection time are applied into `transactions` journals.

| Owns | Does not own |
|------|----------------|
| RemittancePolicy (+ audit) | Chart of accounts |
| SettlementBatch / SettlementLine | MonthlyCutoff (→ `transactions`) |
| Welfare contributions, cases, ledger | Giving statements UI (→ `giving`) |
| Policy/settlement/welfare UI | Payroll / assets |

---

## 2. Models and relationships

```mermaid
erDiagram
  RemittancePolicy ||--o{ RemittancePolicyAuditLog : audited
  SettlementBatch ||--o{ SettlementLine : has
  SettlementLine }o--o| Transaction : source
  Church ||--o{ WelfareContribution : owns
  Church ||--o{ WelfareAssistanceCase : owns
  Member ||--o{ WelfareContribution : optional
  Member ||--o{ WelfareAssistanceCase : requests
  WelfareAssistanceCase ||--o{ WelfareCaseAttachment : files
  Member ||--o{ WelfareMemberLedger : ledger
  WelfareAssistanceCase }o--o| Transaction : disbursement
```

### `RemittancePolicy`
- `offering_type`: TITHE / COMBINED / WELFARE  
- `application_scope`: GROSS_COLLECTION / SETTLEMENT_FROM_BELOW  
- `unit_type`: CHURCH / DISTRICT / CONFERENCE / UNION / GENERAL_CONFERENCE  
- `unit_id` (UUID), `retain_percent`, `remit_percent` (**must sum to 100**)  
- Effective dating: `effective_from`, `effective_to`, `is_active`

### `SettlementBatch` / `SettlementLine`
- Status: DRAFT / POSTED / VOID  
- From/to unit type+id, period, gross/retain/remit amounts  
- Lines may link `source_transaction`

### Welfare
- `WelfareContribution` — church, optional member, optional transaction, amount, anonymous flag  
- `WelfareAssistanceCase` — PENDING → UNDER_REVIEW → APPROVED/REJECTED → DISBURSED / CANCELLED; types MEDICAL/BEREAVEMENT/EDUCATION/EMERGENCY/OTHER; unique `(church, case_number)`  
- `WelfareCaseAttachment` — file upload  
- `WelfareMemberLedger` — CONTRIBUTION / REQUEST / DISBURSEMENT / ADJUSTMENT; IN/OUT/NEUTRAL  

**Managers:** none custom.

**Current layering (Phase 2 / P1-2 Remittance slice):**

```
Views → Services → Selectors → Repositories → Models
```

| Layer | File | Role |
|-------|------|------|
| Selectors | `remittance/selectors.py` | Scoped reads (policies, settlements, welfare cases/contributions/ledger, unit lookups, fund/payable aggregates) |
| Repositories | `remittance/repositories.py` | Persistence writes (policy/settlement/welfare/audit/attachment/ledger) |
| Services | `remittance/services.py`, `welfare_services.py` | Splits, settlement draft/post, unit scope, welfare lifecycle, fund sufficiency |

Views no longer call remittance model managers / `filter_by_church` directly; journal line creates go through `transactions.repositories` where remittance posts GL.

---

## 3. Business rules (Current)

1. Retain% + remit% = 100 (model `clean`).  
2. `post_offering_credit_lines` splits gross per church collection policy into retention + remit payable accounts.  
3. Settlement draft computes remit payable / received-from-below; `post_settlement_batch` posts church-level balanced TRANSFER journals via PENDING + `approve_module_journal` (authorized checker via `actor_may_decide`) and marks POSTED. **Hierarchy pairs (Current):** district→conference, conference→union, union→general conference post the remit portion on **each child church CoA** (debit from-level clearing, credit to-level clearing via `remittance/hierarchy_posting.py`). GC clearing accounts `GC_TITHE_REMIT` / `GC_COMBINED_REMIT` are seeded with the extended chart. MonthlyCutoff and SettlementBatch remain separate tables — the remittance desk wraps both in UI. If the poster is not an eligible GL checker distinct from the batch creator, posting raises `RemittancePolicyError` and the batch stays DRAFT.
3. **Cross-path (Current):** settlement reclassifies payable → district clearing; bank remittance may follow for the same month and debits clearing first, then payable. UI: shared two-lane legend (`includes/remittance_flow_legend.html`) on Remittance desk, Settlement desk, and remittance payment — **ledger reclass vs cash payment**. The **Remittance desk** (`dashboard:cutoff`) shows this as a numbered path: open working day → confirm due → optional settlement → **remittance payment screen** (`transactions:record_remittance`) → checker approval. The desk links to the payment screen (it does not POST the journal itself). On REMIT journal approval, a **`RemittanceInboundReceipt`** row is created for the district; a scoped officer with `post_settlements` confirms bank receipt on Settlement Desk (`remittance:inbound_receipt_confirm`) before upward settlement work. Maker (church treasurer who recorded payment) cannot confirm. Double cash payout is blocked while a **PENDING** remittance journal exists for the cutoff, or when `transferred` is true **and** outstanding payable+clearing is zero. A stale `transferred` flag with remaining GL does not block a remainder payment. Recording payment requires an **open working day**. Hierarchy **district → conference** drafts can be **Posted** from the Settlement Desk (`post_settlements`); union/GC drafts stay review-only. Conference/union/GC desks draft from **child units that settle to that desk** (districts on a conference desk). Upward drafts from the desk itself are offered only when a parent exists (conference linked to a union). A conference with no union cannot settle upward.  
4. Welfare disbursement requires sufficient WELFARE_FUND balance; posts via unlocked journal lines then `approve_module_journal` (case row locked with `select_for_update`); links `disbursement_transaction`; rejects duplicate disbursements with audit. The GL checker is the disburser and MUST pass `actor_may_decide` for that journal and MUST NOT be the case approver (`created_by`). `disburse_welfare` is not GL approval authority — a church treasurer typically cannot complete disbursement unless they hold a valid in-scope `approve_transactions` delegation. Fail closed: case stays APPROVED, no DISBURSED journal. Next action: a second in-scope officer with `approve_transactions` (or valid delegation), who is not the case approver and is not District Administrator, must disburse.
5. Voiding a transaction can call `void_welfare_for_transaction`.  
6. Feature gate: `remittance` (and welfare UI checks `welfare_module_enabled`).  
7. **Period pack (Current):** Settlement Desk `settlements/pack/` and Report Center `settlement_register` show posted batches (by `posted_at` date), linked TRANSFER journals, and remittance payment journals. Scoped to manageable churches / desk. File export requires `export_reports_*` and writes `ReportAccessAuditLog`. HTML print is a view (`view_remittance` / settlement desk GET). Union/GC drafts are omitted.  
8. Manual welfare contribution posts a WELFARE receipt on the **open working day**. The register date field defaults to that day. Working-day or period refusals raise `RemittancePolicyError` and flash; they must not 500.
9. **District funeral collections** are **not** welfare. Record them as `contributions` campaigns (`DISTRICT_FUNERAL` holding). Do not use the Welfare Register. Settlement Desk does not auto-push those gifts.

---

## 4. Services (Current)

**`remittance/services.py`:** `calculate_split`, `get_active_policy`, `get_church_collection_policy`, `post_offering_credit_lines`, `ensure_default_policies_for_church`, settlement draft/post, fund balances, policy save/audit, **scoped** `get_unit_choices` / `unit_in_user_scope`.

**`remittance/period_pack.py`:** `build_settlement_period_pack` (posted batches + linked journals + REMIT payments).

**`remittance/inbound_receipt.py`:** `create_inbound_receipt_for_approved_remittance`, `create_inbound_receipt_for_posted_hierarchy_batch` (district→conference), `confirm_inbound_receipt`, `dispute_inbound_receipt`, `assert_district_ready_for_upward_post`.

**`remittance/month_close.py`:** `build_month_close_checklist` on the remittance desk.

**`remittance/controls_posture.py`:** `build_remittance_controls_posture` — Enterprise controls summary (pending confirm, disputes, gate overrides). CSV export via `audit:remittance_posture_export` (scoped; audit event logged).

**Dashboard MTD (Current):** congregation KPIs use the **open working day’s calendar month** (`dashboard/finance_period.py`), not the server clock. Mission Control rollup sums each church’s business month when “All churches” is selected.

**Settlement draft dates (Current):** church and hierarchy drafts use a single **Month** control (`settlement_month`, HTML `type=month`). The server expands to the **full calendar month** (1st through last day), aligned with the open working month default (`default_church_settlement_period`). Settlement Register / period pack accept `?month=YYYY-MM` the same way.

**Inbound confirm deep links (Current):** dashboard alerts, action queue, notifications, and controls posture use `inbound_confirm_settlements_url` → Settlement desk with `?desk=<recipient>&inbound=<receipt_id>#inbound-receipt-<receipt_id>` so officers land on **Confirm church remittances** (not the Incoming batches tab).

**`remittance/welfare_services.py`:** contribution/ledger, case lifecycle (create, review, approve, reject, cancel, disburse), manual contribution, statements, dashboard KPIs, `can_view_member_welfare`.

Note: thin wrappers of some welfare functions also exist on `services.py` for convenience.

---

## 5. Permissions (Current)

| Code | Helper |
|------|--------|
| `view_remittance` | `can_view_remittance` |
| `manage_remittance_policy` | `can_manage_remittance_policy` |
| `manage_settlements` | `can_manage_settlements` |
| `post_settlements` | `can_post_settlements` — settlement post gate |
| `export_reports_csv` / `excel` / `pdf` | desk period-pack file download |
| `view_welfare` | `can_view_welfare` |
| `manage_welfare_cases` | `can_manage_welfare_cases` |
| `approve_welfare` | `can_approve_welfare` |
| `disburse_welfare` | `can_disburse_welfare` |

Views also accept `manage_finances` on some finance/policy gates.

**Institution:** `Denomination.remittance_block_upward_without_confirm` (System settings) — when **on** (default), upward settlement post requires confirmed inbound receipts for the period. When **off**, posting is allowed; `FinancialAuditLog` records `upward_post_inbound_override`, the UI flashes a warning, and the dashboard banner notes unconfirmed inbound items.

**Current:** District remittance **payment** (`transactions:record_remittance`) requires `manage_finances`. Default SECRETARY does **not** have that code (receipts/expenses remain). Hierarchy and treasury still do. The remittance desk (`dashboard:cutoff`) is **read** for `view_dashboard_finance` / `run_cutoff` / `manage_finances` (nav and GET match). Saving a cut-off snapshot still requires `manage_finances` or `run_cutoff`. Default **District Treasurer** has `post_settlements` (confirm inbound church remittances and post district→conference batches) but not `manage_finances` (cannot record church payment or save a cut-off snapshot). Re-seed with `python manage.py seed_permissions --reset` to apply on existing databases.

---

## 6. URL structure (Current)

`/remittance/` (`app_name=remittance`):

| Path | Name |
|------|------|
| `` | `index` (policies) |
| `policies/add/`, `policies/<uuid>/edit/` | policy CRUD |
| `settlements/`, `settlements/pack/`, `settlements/<uuid>/post/` | settlements + hierarchy Settlement Desk + period pack |
| `inbound-receipts/<uuid>/confirm/` | `inbound_receipt_confirm` (POST, district bank receipt) |
| `inbound-receipts/<uuid>/dispute/` | `inbound_receipt_dispute` (POST) |
| `welfare/`, `welfare/member/<uuid>/` | welfare index / member statement |
| `welfare/cases/<uuid>/`, `…/action/` | case detail / actions |

---

## 7. Forms / Views / Templates

**Forms:** `RemittancePolicyForm`, `SettlementDraftForm`, `HierarchySettlementDraftForm`, welfare forms.

**Views:** policy index/create/edit; settlement list/post (`remittance/settlement_desk.py` org scope); welfare views.

**Templates:** `templates/remittance/` (`settlements.html` — desk KPIs, tabs, filters, period-pack entry; `settlement_pack.html` — printable register; `welfare.html` — compact KPIs, one form at a time via `?form=contrib|assist`, default Record Contribution).

---

## 8. Signals

**None** dedicated in remittance. Integrations are call-ins from ledger/transactions posting and void hooks. In-app notices: `remittance/notifications.py` (settlement posted, remittance payment approved, welfare case submit/resolve).

---

## 9. Middleware dependencies

- Auth + CSRF (global).  
- `DenominationContextMiddleware` / `UserScopeMiddleware` for tenant wall and church scope.  
- `require_feature("remittance")` on most module views; **settlements** allow hierarchy overseers with `manage_settlements` / `manage_finances` even without an active church context (desk is org-scoped, not client-filtered).  
- `LoginRateLimitMiddleware` / maintenance — platform-wide only.

---

## 10. Cross-module interactions

```mermaid
flowchart LR
  LED[ledger / receipt post] --> Split[post_offering_credit_lines]
  Split --> TXN[Transaction lines]
  SET[post_settlement_batch] --> TXN
  WEL[disburse_welfare_case] --> TXN
  TXN -->|void| VW[void_welfare_for_transaction]
  GIV[giving] -->|read welfare summary| WELSVC[welfare_services]
  REP[reports welfare_register / settlement_register] --> WEL
  PACK[settlement period pack] --> SET
  PACK --> TXN
```

---

## 11. Financial implications

- Creates/updates GL lines on collection (payables/retention/welfare).  
- Settlement posting creates hierarchy transfer journals.  
- Disbursement debits welfare fund; must remain balanced via txn services.  
- **Dual path (Current):** MonthlyCutoff bank remit and SettlementBatch UIs coexist; settlement reclassifies liability, bank remittance moves cash and clears clearing/payable (`remittance.services.build_remittance_payment_debits`).

---

## 12. Security considerations

- Church/unit scoping on policies and welfare.  
- **Unit pickers (P0-12):** `get_unit_choices` always requires an authenticated user and returns only units inside `manageable_scope_units` (institution) or platform managed denominations; never a global unscoped list. Out-of-scope `unit_id` on save/edit/index is rejected and written to `RemittancePolicyAuditLog` (`SCOPE_VIOLATION`).  
- Welfare attachments under media — permission-gated views.  
- Maker-checker style: approve vs disburse separate permissions.  
- Do not expose anonymous contribution member when `is_anonymous`.

---

## 13. Known architectural gaps

- Dual remittance UIs remain (MonthlyCutoff bank remit vs SettlementBatch); **sequential workflow** settlement → bank payment is supported; bank remit alone still clears payable directly.
- District+ settlement ledger posting not implemented (POST refused; batch stays DRAFT).  
- Thin wrappers in `services.py` over `welfare_services.py`.  
- Some welfare paths still import legacy `accounts.permissions.can_manage_finances`.  
- Policy keyed by `unit_type`+`unit_id` without DB FK to org models.  
- Soft-delete not implemented.  
- No DRF API.

---

## 14. Planned (AGENTS.md) vs Recommended

| Topic | Current | Planned | Recommended |
|-------|---------|---------|-------------|
| Remit lifecycle | Policies + settlements + cutoff | Unified treasury remittance | Document one operational path; deprecate the other |
| Welfare | Full case workflow | Broader benevolence | Keep ledger authoritative |
| Soft-delete | None | Soft-delete columns | Prefer void/cancel statuses for financials |

**Must not change:** retain+remit=100; posting through transactions balance rules; welfare fund sufficiency check before disburse.
