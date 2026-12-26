"""Statement roles for every chart-of-accounts type.

Balance Sheet and surplus use these roles so an account cannot fall off both
the Balance Sheet and the operating surplus line.
"""

from transactions.models import Account

ROLE_ASSET = "asset"
ROLE_CONTRA_ASSET = "contra_asset"
ROLE_LIABILITY = "liability"
ROLE_FUND = "fund"
ROLE_OPERATING_INCOME = "operating_income"
ROLE_OPERATING_EXPENSE = "operating_expense"

ACCOUNT_STATEMENT_ROLES = {
    "CASH": ROLE_ASSET,
    "BANK": ROLE_ASSET,
    "REMITTANCE_RECEIVABLE": ROLE_ASSET,
    "FIXED_ASSET": ROLE_ASSET,
    "ACCUMULATED_DEPRECIATION": ROLE_CONTRA_ASSET,
    "DISTRICT_PAYABLE": ROLE_LIABILITY,
    "TITHE_REMIT_PAYABLE": ROLE_LIABILITY,
    "COMBINED_REMIT_PAYABLE": ROLE_LIABILITY,
    "SALARIES_PAYABLE": ROLE_LIABILITY,
    "PAYE_PAYABLE": ROLE_LIABILITY,
    "SSNIT_PAYABLE": ROLE_LIABILITY,
    "PENSION_PAYABLE": ROLE_LIABILITY,
    "WELFARE_FUND": ROLE_FUND,
    "COMBINED_RETENTION": ROLE_FUND,
    "TITHE": ROLE_OPERATING_INCOME,
    "COMBINED": ROLE_OPERATING_INCOME,
    "INCOME": ROLE_OPERATING_INCOME,
    "EXPENSE": ROLE_OPERATING_EXPENSE,
    "SALARY_EXPENSE": ROLE_OPERATING_EXPENSE,
    "EMPLOYER_SSNIT_EXPENSE": ROLE_OPERATING_EXPENSE,
    "DEPRECIATION_EXPENSE": ROLE_OPERATING_EXPENSE,
}

ASSET_ROLES = frozenset({ROLE_ASSET, ROLE_CONTRA_ASSET})
CREDIT_NORMAL_BALANCE_ROLES = frozenset({ROLE_LIABILITY, ROLE_FUND})
OPERATING_ROLES = frozenset({ROLE_OPERATING_INCOME, ROLE_OPERATING_EXPENSE})

BALANCE_SHEET_GROUPS = (
    (
        "Assets",
        (
            ("Current assets", frozenset({"CASH", "BANK", "REMITTANCE_RECEIVABLE"})),
            ("Non-current assets", frozenset({"FIXED_ASSET", "ACCUMULATED_DEPRECIATION"})),
        ),
    ),
    (
        "Liabilities",
        (
            (
                "Remittance and district payables",
                frozenset({"DISTRICT_PAYABLE", "TITHE_REMIT_PAYABLE", "COMBINED_REMIT_PAYABLE"}),
            ),
            (
                "Payroll payables",
                frozenset({"SALARIES_PAYABLE", "PAYE_PAYABLE", "SSNIT_PAYABLE", "PENSION_PAYABLE"}),
            ),
        ),
    ),
    (
        "Net assets",
        (("Restricted funds", frozenset({"WELFARE_FUND", "COMBINED_RETENTION"})),),
    ),
)


def statement_role(account_type):
    return ACCOUNT_STATEMENT_ROLES.get(account_type)


def types_for_roles(*roles):
    wanted = set(roles)
    return {code for code, role in ACCOUNT_STATEMENT_ROLES.items() if role in wanted}


def unclassified_chart_types():
    chart_types = {code for code, _label in Account.ACCOUNT_TYPES}
    return sorted(chart_types - set(ACCOUNT_STATEMENT_ROLES))


def balance_sheet_amount(account_type, signed_balance):
    """Present a signed GL balance on the Balance Sheet.

    Assets keep the debit-positive sign, so accumulated depreciation reduces
    assets. Liabilities and funds are credit-normal, so a credit balance is
    shown as a positive claim and a debit balance reduces that claim.
    """
    role = statement_role(account_type)
    if role in CREDIT_NORMAL_BALANCE_ROLES:
        return -signed_balance
    return signed_balance
