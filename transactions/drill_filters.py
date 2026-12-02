"""Dashboard KPI → transaction list drill-down (account lines + type)."""

from __future__ import annotations

from transactions.models import Account

_VALID_ACCOUNT_TYPES = frozenset(code for code, _ in Account.ACCOUNT_TYPES)

# Keys match dashboard MTD KPI widgets (`mtd` query param).
MTD_DRILL: dict[str, dict[str, str]] = {
    "tithe": {
        "accounts": "TITHE,TITHE_REMIT_PAYABLE",
        "type": "RECEIPT",
    },
    "combined": {
        "accounts": "COMBINED_RETENTION,COMBINED_REMIT_PAYABLE",
        "type": "RECEIPT",
    },
    "income": {
        "accounts": "INCOME,COMBINED_RETENTION",
        "type": "RECEIPT",
    },
    "expense": {
        "accounts": "EXPENSE",
        "type": "EXPENSE",
    },
}


def parse_account_types_param(raw: str) -> tuple[str, ...]:
    """Parse comma-separated account types; ignore unknown values."""
    if not raw:
        return ()
    out = []
    for part in raw.split(","):
        key = part.strip().upper()
        if key in _VALID_ACCOUNT_TYPES:
            out.append(key)
    return tuple(out)


def mtd_drill_account_types(mtd_key: str) -> tuple[str, ...]:
    spec = MTD_DRILL.get((mtd_key or "").strip().lower())
    if not spec:
        return ()
    return parse_account_types_param(spec.get("accounts", ""))


def mtd_drill_txn_type(mtd_key: str) -> str:
    spec = MTD_DRILL.get((mtd_key or "").strip().lower())
    if not spec:
        return ""
    txn_type = (spec.get("type") or "").strip().upper()
    if txn_type in {"RECEIPT", "EXPENSE", "TRANSFER", "PAYROLL", "CAPITAL"}:
        return txn_type
    return ""