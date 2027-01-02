# UI polish audit (Current)

Submenu review across staff navigation (Finance, People, Communications, Administration, Reports, etc.) with **Design System v5** (`static/css/style.css`, cache `?v=20261130ui5`).

## Issues found (before v5)

| Area | Issue |
|------|--------|
| **Global** | Mixed page rhythm: many `page-container` pages without `page-shell` gap/layout. |
| **Cards** | `p-4 p-md-5` and Bootstrap `fs-3` KPI tiles (e.g. Assets overview) felt oversized vs compact finance lists. |
| **Forms** | Inconsistent wrappers: some forms without `compact-form` / `form-card-inner` grid. |
| **Filters** | Heavy shadows and padding on `filter-bar` stacked with cards. |
| **Typography** | Duplicate metric rules (1.5rem vs 1.2rem); UCC titles at 1.15rem with 0.9rem body copy. |
| **Controls** | Occasional `form-control-lg` outside auth pages. |
| **UCC / Admin** | Permission matrix and activity log missing `page-shell`. |

## Fixes applied (Current)

- **v5 CSS layer**: unified `main .page-container` gap, medium card padding, calmer filters, compact metrics, UCC type scale, quieter alerts/help text.
- **Templates**: Assets overview → `metrics-row`; activity log, report center, permission matrix → `page-shell`; shared `form_card` / `form_shell` → `card-body--compact` + `compact-form`.
- **Reconciliation form**: compact form card pattern.

## Recommended (per screen, when touching templates)

1. Prefer `{% include "includes/form_open.html" %}` … `form_close` for create/edit flows.
2. Use `metrics-row` / `metric-card` instead of ad-hoc `row` + `fs-3` cards.
3. Keep filters inside `filter_disclosure` on long lists.
4. Avoid inline `style="max-width:…"` on fields — use `field-w-sm` / `field-w-md` or `form-group--short`.

## Submenu coverage map (staff mega-menu)

| Menu | Representative submenus | Template pattern |
|------|-------------------------|------------------|
| Home | Dashboard, inbox, cutoff | `dashboard/*`, `page-shell` on newer pages |
| People | Members, visitors, transfers, meetings, departments | `members/*`, `meetings/*` — mostly `metrics-row` + filter disclosure |
| Finance | Receipts, pending, ledger, budgets, remittance, payroll, assets | `transactions/*`, `ledger/*` — `page-shell` on lists; forms migrating to `compact-form` |
| Communications | Announcements, calendar | `announcements/*` |
| Reports | Report center, runners | `reports/*` |
| Administration | Users, permissions, organization, audit | `accounts/*`, `permissions/*`, `organization/*` — UCC nav + tighter v5 type |

Visual QA after deploy: hard-refresh (`Ctrl+F5`) so `style.css?v=20270102r2` loads.

## Wave 2 roll-out (Current)

- `page-shell` + `compact-form` on **Organization**, **Payroll**, **Remittance**, and selected **Members** form templates.
- Shared `form_open.html` / `form_close.html` use `card-body--compact`.
- Operator deploy: `docs/VPS_RELEASE_WAVE.md` and `scripts/vps_smoke.sh`.

## Wave 3 roll-out (Current)

- **`page-shell`** on Communications (announcements), Meetings, Budgets list, Assets subpages, Ledger hub, and finance adjustment/receipt confirmation screens.
- **Ledger** category/account create-edit → `compact-form` + `form_actions` (replaces `data-card p-4`).
- **Record Receipt / Record Expense** → `page-shell` + compact form card body (category JS unchanged).
- **Shared `form_actions`** on announcements, budgets, meetings, and asset register forms.

## Wave 4 roll-out (Current)

- **`page-shell`** on contribution campaigns, approvals, intelligence alerts, and member giving statement/index.
- **Campaign form** compact card; **org** union/GC/church transfer + **members** flows → shared `form_actions`.
- **Spiritual gift** form → `form_open` / `form_close`.

## Wave 5 roll-out (Current)

- **Reports** welfare/export → `page-shell`; report runners keep `page-container--report-run` + shell.
- **Payroll** compensation form → `card-body--compact`, `form-control-sm`, `form_actions`.
- **Portal** profile + staff submissions → `page-shell`.
- **Deploy:** `vps_smoke.sh` checks staff dashboard redirect; pass `HEALTH_TOKEN` when probes are token-gated.

## Wave 6 roll-out (Current)

- **CSS** `page-container--narrow` / `--narrow-md` for portal password-reset and confirm flows (cache `style.css?v=20261130ui6`).
- **Portal** compact cards on reset/confirm/change-password screens.
- **`form_actions`** optional `secondary_url` (member edit → Timeline).
- **Deploy:** `DEPLOYMENT_CHECKLIST.md` §C references `scripts/vps_smoke.sh`.

## Wave 7 roll-out (Current)

- **Print slips:** shared `print-document` / `print-document__toolbar` in `style.css?v=20261130ui7`; campaign remit + collection pack; settlement register print hides filters.
- **Approvals** journal steps policy → compact form + `form_actions`.
- **Staff password reset** (`registration/*`) → compact auth cards.

## Wave 10 roll-out (Current)

- **Vertical space:** hide duplicate eyebrow when module tabs exist; drop page subtitle/lead/breadcrumbs from the content header (title tooltip keeps the hint); compact page padding and `mb-3`/`mb-4`.
- **Tiles:** KPI/metric rows use flex (no stretched empty cards); report-center cards drop long descriptions and oversized icons.
- **Reports run:** identity sits in the filter row; letterhead/period stay print-only so the table starts higher. CSS cache `style.css?v=20270102r2`.

## Wave 9 roll-out (Current)

- **Reports run:** identity bar (title + period + church) on every generate screen; table reports share statement chrome (`stmt--table`); notes/KPIs denser; CSS cache `style.css?v=20270102r1`.
- **Cash counts:** till vs books, anytime (Finance → Cash counts).

## Wave 8 roll-out (Current)

- **Transaction confirmation** (`receipt.html`): `print-document` toolbar parity; print styles in global CSS.
- **Institution branding** compact form + `form_field` / `form_actions`.
- **Intelligence risk policy** compact grouped form (replaces `form.as_p`).
- Cache: `style.css?v=20261130ui8`.

**Next batches:** residual `data-card` forms, portal home rhythm, UI polish complete sign-off doc.

## Administration & platform (v5 extension)

| Surface | Polish |
|---------|--------|
| **User Control Center** (`accounts/*`, `permissions/*`) | `page-shell` on list/form pages; inherits global v5 typography and filters. |
| **Django `/admin/`** | `churchhub_admin.css?v=20261130ui5` — compact tables/fields, Plus Jakarta Sans. |
| **Platform `/platform/`** | `platform.css?v=20261130ui5` — compact forms, stats, tables. |

## Notifications (Current wiring)

| Piece | Behaviour |
|-------|-----------|
| **Bell + account menu** | Server-rendered count via context processor; **live refresh** every 60s via `app.js` → `dashboard:notification_count`. |
| **Home → Notifications** | Main nav item under Home dropdown. |
| **Home inbox widget** | `dashboard:notification_open` marks read then follows safe internal `action_url`. |
| **Platform bell** | Same open URL; platform operators may open `/dashboard/notifications/` (middleware allow-list). |
| **Nav badge** | Unread count on the **bell** (and account menu) only — not on the Home tab. |