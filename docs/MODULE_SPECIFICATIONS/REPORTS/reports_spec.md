# Reports Module Specification

**App:** `reports`  
**Mount:** `/reports/`  
**Companions:** `docs/API/API_CONVENTIONS.md` (no DRF), `AGENTS.md` §5  
**Source of truth:** Live Django code

| Label | Meaning |
|-------|---------|
| **Current** | Implemented |
| **Planned (AGENTS.md)** | Broader analytics / BI exports |
| **Recommended** | Future improvements |

---

## 1. Purpose and responsibilities

Central **read-only report catalog** with hierarchy filters, period selection, sync export (CSV/Excel/PDF), optional async `ReportExportJob`, and `ReportAccessAuditLog`. Also hosts shared `exporters` used by giving and other apps.

| Owns | Does not own |
|------|----------------|
| REPORT_CATALOG + builders | Transaction posting |
| Export jobs + access audit | Module-specific dashboards (partial overlap) |
| Welfare statement helper view | Platform ops health (→ sitecontrol) |

---

## 2. Models and relationships

### `ReportExportJob`
UUID; user; report_key; format; status; params JSON; result file/path as implemented; timestamps.

### `ReportAccessAuditLog`
Immutable-style access log: user, report_key, action, params, row_count, church, export_format.

**Managers:** none custom.

```mermaid
erDiagram
  User ||--o{ ReportExportJob : requests
  User ||--o{ ReportAccessAuditLog : access
  Church ||--o{ ReportAccessAuditLog : optional
```

---

## 3. Business rules (Current)

1. Access requires `view_reports` **plus** domain permission (`finance` / `members` / `overseer` per catalog).  
2. Feature gates fail closed without church (`advanced_reports`, `payroll`, `assets`, `remittance`, `budgets`).  
3. Hierarchy filters resolve manageable churches only.  
4. Detail rows soft-capped (`REPORT_ROW_LIMIT = 500`). The Detailed Financial Report (`general_ledger`) lists approved journal lines with narration and stops at whole journals when the cap is reached.  
5. Builders are read-only ORM aggregates — must not post journals.  
6. **Settlement Register** (`settlement_register`) lists posted `SettlementBatch` rows by **posted date**, linked `SettlementLine.source_transaction` journals, and district remittance payment journals (`FinancialAuditLog.action=REMIT`). Union/GC drafts that stay unposted are omitted. The same pack is available from Settlement Desk (`remittance:settlement_pack`) for users with settlement view rights who may lack Report Center access.  
7. **Trial Balance** omits accounts whose signed net as of period end is zero (unused chart accounts were already omitted). Totals still use remaining debit/credit rows. **Show zeros** (`show_zeros=1`) includes posted accounts that net to zero. The Trial Balance is cumulative through the period end date.
7a. **Balance Sheet** is presented as a Statement of Financial Position as of the period end date, in two columns: Assets on the left, Liabilities and Equity on the right. Each amount column shows the period-end date and the same date one year earlier. Each column ends with a matching grand total: **Total assets** on the left and **Total liabilities and equity** on the right. `reports/statement_classification.py` classifies every `Account.account_type`. Equity lists **Restricted funds** (Welfare Fund and Combined Retention) and Current Year Earnings (Net Income). Combined Retention is a fund and is excluded from earnings. Liability and fund amounts keep their sign (a debit balance reduces the claim). Contra-asset balances stay signed, so accumulated depreciation reduces assets. The statement is in balance when assets equal liabilities plus equity. PDF export omits the KPI strip so the two-column statement is the first figures on the page. Year-end close into an equity account is not implemented: the chart has no retained-earnings account type.  
8. **Financial Summary** operating income / operating net include **Combined Retention Income** (the church share of combined offering). Tithe and combined remittance payable are excluded from operating income. Combined MTD on the dashboard remains gross collected.
9. **Statement presentation (Current):** Report run pages show a compact identity line (report name, period, church/scope) above Year, period, dates, Generate, and export so the statement table starts on the first screen. Table-only finance results use the same `.stmt` chrome. Conference, zone, district, and church scope stay collapsed unless a scope filter is already applied. When the report covers more than one church and no hierarchy filter is set, the letterhead says **All churches in your access scope**. Finance reports with `data.statement.sections` render the `.stmt` document layout (letterhead with denomination/platform logo, scope, KPI strip, expandable sections, print control). PDF/Excel exports for those reports use section-aware exporters (`export_statement_pdf` / `export_statement_excel`); async jobs pass full `build_report()` payload into `build_export_bytes`. Cash & Bank Position uses the same statement shell. Detailed Financial Report groups journals by business date on screen; PDF uses `export_ledger_pdf` (grouped journals). Tithe & Offering and Campaign Register use the same statement shell for on-screen/PDF review. CSV and flat table layout remain via `?layout=table` or CSV export.

10. **End of Year Detailed Report (Current):** Composite pack with optional sections (`eoy_<key>` query flags). Default period on first open is **last calendar year**; finance reports expose period presets (last calendar year, YTD, last month, last quarter). Filters persist per user in session (`report_center_filters`).

11. **Income Statement and monthly receipts/expense grid (Current):** Finance reports (including the Income Statement) offer a **Year** filter that loads 1 January–31 December of that year. The Income Statement lists operating income, **Fund receipts** (Welfare Fund and Combined Retention), and expense. **Net surplus / (deficit)** = operating income − expense. Fund receipts are excluded so the net matches Current Year Earnings on the Balance Sheet. The monthly grid sits under the statement tables and stays collapsed on the Income Statement until opened. The grid uses the same split: **Operating receipts** (Tithe, Combined Offering, Income), **Fund receipts**, **Expense**. Remittance payables are not listed. Account names link to `/reports/account/<uuid>/` (**Account activity**) with the report period and hierarchy preserved; journal lines are church-scoped and permission-checked. Financial Summary still treats Combined Retention as operating income.

### Catalog keys (Current)

| Key | Domain | Extra gate |
|-----|--------|------------|
| financial_summary, general_ledger, tithe_report | finance | — |
| trial_balance, balance_sheet, income_statement, cash_position, end_of_year_detailed | finance | `advanced_reports` |
| payroll_summary | finance | feature `payroll` |
| asset_register, depreciation_schedule | finance | feature `assets` |
| asset_hierarchy_rollup | overseer | feature `assets` |
| welfare_register | finance | feature `remittance` |
| settlement_register | finance | feature `remittance` |
| campaign_register | finance | feature `contribution_campaigns`; type filter defaults to district funerals (`campaign_kind`) |
| budget_vs_actual | finance | feature `budgets` |
| member_summary, transfer_report, attendance_summary | members | — |
| hierarchy_rollup | overseer | — |

---

## 4. Services (Current)

**Layering (Phase 2 / P1-2 Reports slice):**

```
Views → Services → Selectors → Repositories → Models
```

| Layer | File | Role |
|-------|------|------|
| Selectors | `reports/selectors.py` | Church/hierarchy scope, transaction/member/welfare/attendance querysets, account balance aggregates, export-job reads |
| Repositories | `reports/repositories.py` | `ReportAccessAuditLog` writes; `ReportExportJob` create/save |
| Services | `reports/services.py` | Access gates, period resolution, builders/formatting, `audit_export` / `log_report_access` |
| Classification | `reports/statement_classification.py` | Account-type roles for Balance Sheet sections and operating surplus |
| Exporters | `reports/exporters.py` | CSV / Excel / PDF bytes (unchanged) |

**`reports/services.py`:** `user_may_access_report`, `reports_for_user`, date range resolve, `build_report`, per-report builders (including `_settlement_register_report` → `remittance.period_pack`), hierarchy context, `log_report_access`, `audit_export` (domain CSV/Excel/PDF downloads → `ReportAccessAuditLog` via repository).

**`reports/exporters.py`:** CSV / Excel / PDF table exporters; `build_export_bytes`.

**`reports/registry.py`:** `REPORT_CATALOG`, `PERIOD_CHOICES`.

Domain modules that export via `reports.exporters` should call `audit_export` before returning the file response.

`tests_layers.py` characterizes church scope, forged-ID isolation, export audit, and export-job ownership.
---

## 5. Permissions (Current)

Primary: `view_reports`. Domain checks reuse `can_manage_finances`, `can_view_members` / `can_manage_members`, `can_view_all_churches`.

---

## 6. URL structure (Current)

`/reports/` (`app_name=reports`):

| Path | Name |
|------|------|
| `` | `index` |
| `welfare-statement/` | `welfare_statement` |
| `exports/<uuid>/`, `…/download/` | async job status/download |
| `<slug:report_key>/` | `run` |

---

## 7. Forms / Views / Templates

**Forms:** `ReportFilterForm`, `WelfareStatementForm`.

**Views:** index, run_report (filter + export query params), export job status/download, welfare_statement.

**Templates:** `templates/reports/`.

---

## 8. Signals

**None.**

---

## 9. Middleware dependencies

Auth, CSRF, church/denomination scope, feature checks inside services, maintenance/login limits.

---

## 10. Cross-module interactions

```mermaid
flowchart TB
  R[reports.build_report] --> TXN[transactions]
  R --> MEM[members]
  R --> PAY[payroll]
  R --> AST[assets]
  R --> WEL[remittance welfare]
  R --> BUD[budgets]
  GIV[giving] --> EXP[reports.exporters]
```

---

## 11. Financial implications

Reports **consume** approved/period-scoped financial data; they must never mutate journals. Trial balance and statements classify account types through `reports/statement_classification.py`.

---

## 12. Security considerations

- Dual permission (catalog + domain).  
- Fail-closed feature flags.  
- Access auditing.  
- Export jobs owned by requesting user.  
- Hierarchy scoping prevents cross-tenant leakage.  
- Sensitive giving detail remains permission-aware in source apps.

---

## 13. Known architectural gaps

- No Power BI / live sheet connectors.  
- Row limit truncation.  
- Account type classification for statements is domain-type based (not classic A/L/E).  
- Async export depends on storage/worker availability as implemented.  
- No REST report API.

---

## 14. Planned vs Recommended

| Topic | Current | Planned (AGENTS) | Recommended |
|-------|---------|------------------|-------------|
| Formats | CSV/Excel/PDF | + BI connectors | Keep exporter shared |
| Catalog | Registry dict | Expand modules | Add keys only with builders + tests |
| Soft-delete | N/A (read) | — | Preserve audit immutability |

**Must not change:** fail-closed feature gates; hierarchy church resolution; read-only builders.
