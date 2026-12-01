# Budgets Module Specification

**App:** `budgets`  
**Mount:** `/budgets/`  
**Role:** Budget planning UI, variance, KPIs, and exports over `transactions.Budget`  
**Companions:** `../TRANSACTIONS/transactions_spec.md`, `../FINANCE/finance_spec.md`, `AGENTS.md` §3 (Budgets)

| Label | Meaning |
|-------|---------|
| **Current** | Implemented |
| **Planned** | AGENTS aspirations |
| **Must not change** | Integrity invariants |

---

## 1. Purpose

Church/district/conference/department **budget planning** with budget-vs-actual variance against approved journals. This app does **not** own a Budget model — persistence is `transactions.Budget`.

---

## 2. Responsibilities (Current)

| Owns | Does not own |
|------|----------------|
| Planning UI + forms | Budget table schema |
| Variance / KPI / export shaping | Journal posting |
| Duplicate validation + delete guards | Period/working-day models |
| Feature flag `budgets` | Formal Draft→Approved→Locked status machine |

---

## 3. Architecture (Current)

```mermaid
flowchart LR
  UI[budgets views] --> Svc[budgets.services]
  Svc --> Sel[budgets.selectors]
  Svc --> Rep[budgets.repositories]
  Sel -->|read| BUD[transactions.Budget]
  Sel -->|actuals| LIN[TransactionLine]
  Rep -->|save/delete| BUD
  Rep -->|audit| AUD[FinancialAuditLog]
```

**Critical:** Transactions owns Budget persistence. Budgets provides workflows, reports, and UI.

**Layering (P1-2):** Views → services → selectors/repositories → `transactions` models.

---

## 4. Models (Current)

**None local.** `budgets/models.py` is empty.

SoR: `transactions.models.Budget` (levels CHURCH / DEPARTMENT / DISTRICT / CONFERENCE; uniqueness constraints per level).

---

## 5. Services / selectors / repositories (Current)

| Module | Role |
|--------|------|
| `selectors.py` | Scoped budget lists, detail-by-pk, church rollups for actuals, duplicate checks, form Account/Department querysets |
| `repositories.py` | `save_budget`, `delete_budget`, audit via `transactions.repositories.create_audit_log` |
| `services.py` | Scope resolution, variance polarity, KPIs (income/expense split), YTD forecast, year clone, export rows, duplicate validation, delete-when-actuals guard |

`tests_layers.py` characterizes selector reads, repository writes, church isolation, variance, and delete blocked when approved actuals exist.

---

## 6. Views / URLs (Current)

`app_name=budgets` under `/budgets/`: list, create, clone, edit, delete.  
Gates: feature `budgets` + `view_budgets` / `manage_budgets` / `manage_finances`.

List UI uses plain numeric amounts (no currency symbols/badges), Budget vs Actual with **Forecast** — **income** annualizes the last **13 weeks** when active, **expense** uses **day-of-year** YTD pace — year-end status labels, and **Clone budget year** (collapsed) for managers.

Legacy `transactions:budget_report` redirects here.

---

## 7. Approval / lock (Current vs Planned)

| Topic | Current | Planned (AGENTS) |
|-------|---------|------------------|
| Approval | **`transactions.BudgetPlan`** per scope/year/revision: DRAFT → SUBMITTED → APPROVED; submit/approve/reject via `/budgets/` UI; maker–checker (approver ≠ submitter); audit `BUDGET_SUBMIT` / `APPROVE` / `REJECT` | Amendment revisions, work-inbox item |
| Lock | APPROVED → LOCKED via `lock_budgets`; unlock audited | — |
| Controls | Only **APPROVED** or **LOCKED** plans drive variance, forecast KPIs, ledger/payroll budget warnings (`church_budget_line_for_account_year`) | — |
| Notifications | On **submit**, in-app `FINANCE` notices to scoped `approve_budgets` users (maker–checker); dashboard alerts + work inbox count; outcome notice to submitter on approve/reject (`budgets/notifications.py`) | — |

Line edits allowed only on **DRAFT** plans. Existing lines migrated to status **APPROVED** (migration `0026_budget_plan_workflow`).

---

## 8. Church & denomination scoping (Current)

Lists filter by active church (or district/conference for higher levels). `get_editable_budget` enforces tenancy (404 cross-church). Denomination wall via global middleware.

---

## 9. AI agent hard stops

Do **not**:

- Invent a second Budget model or migrations in `budgets`  
- Post journals from this app  
- Claim Draft→Approved→Locked as Current without code  
- Bypass church filters or delete-with-actuals guard  
