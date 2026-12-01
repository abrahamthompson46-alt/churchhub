# Treasury — designated ministry funds (Current)

## Model

- **Receipts** to ministry offering categories credit the matching **INCOME** (or **WELFARE_FUND**) account — e.g. Sabbath School Offering.
- **Ministry spend** must use **Offering Expense** ledger categories (`EXP_SS_*`, `EXP_WM_*`, …) which debit the **same** account and credit Cash/Bank.
- **General Expense** debits operating expense accounts only; it does **not** reduce ministry offering lines.

Tithe and combined offering follow remittance policies; do not treat them like local SS/Youth/WM pots.

## Operators

1. Run `python manage.py seed_ledger --church CODE` after deploy so ministry expense categories exist.
2. On **Record Expense**, search `EXP_…` for the ministry — not General Expense.
3. Home dashboard **Ministry funds** shows net balance per designated account (approved journals only).

## Developers

- Balances: `transactions.ministry_funds` (`account_net_activity`, `ministry_fund_balances`).
- Expense soft warnings: `ledger.services._budget_warning_for_expense` when debit is INCOME/WELFARE_FUND.
- Seed templates: `ledger.services.CATEGORY_TEMPLATES` + `EXTENDED_ACCOUNTS`.