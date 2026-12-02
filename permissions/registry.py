"""Canonical permission catalog for the role-permission matrix.

Expand freely — seed via `python manage.py seed_permissions` (or --reset).
Broad legacy codes keep working via `implies` so existing role grants remain valid.
"""

_ROLE_TREE = {
    "SUPER_ADMIN", "GENERAL_OVERSEER", "UNION_ADMIN", "CONFERENCE_ADMIN",
    "ZONE_DIRECTOR", "DISTRICT_PASTOR",
}
_ROLE_ALL_STAFF = _ROLE_TREE | {
    "LOCAL_PASTOR", "SECRETARY", "TREASURY", "DISTRICT_TREASURY",
}
_ROLE_LEADERSHIP = _ROLE_TREE | {"LOCAL_PASTOR"}
_ROLE_HIERARCHY = set(_ROLE_TREE)
_ROLE_TREASURY_OPS = {"SUPER_ADMIN", "GENERAL_OVERSEER", "CONFERENCE_ADMIN", "TREASURY"}
_ROLE_POLICY = {"SUPER_ADMIN", "GENERAL_OVERSEER", "UNION_ADMIN", "CONFERENCE_ADMIN"}
_ROLE_READ = _ROLE_ALL_STAFF | {"BOARD_MEMBER"}
_ROLE_DEEP_FINANCE_READ = (_ROLE_ALL_STAFF | {"BOARD_MEMBER"}) - {"DISTRICT_PASTOR"}
_ROLE_FINANCE_POST = _ROLE_ALL_STAFF - {"DISTRICT_PASTOR", "DISTRICT_TREASURY"}
_ROLE_JOURNAL_APPROVE = _ROLE_LEADERSHIP - {"DISTRICT_PASTOR"}
_ROLE_ENTERPRISE_AUDIT = _ROLE_DEEP_FINANCE_READ - {"SECRETARY"}
_ROLE_ENTERPRISE_CONTROLS = _ROLE_ENTERPRISE_AUDIT | {"DISTRICT_PASTOR"}


PERMISSION_REGISTRY = {
    # ── Members (12) ──────────────────────────────────────────────
    "view_members": {
        "name": "View Members",
        "category": "Members",
        "description": "Read member directory, profiles, and pastoral records.",
        "default_roles": _ROLE_ALL_STAFF | {"BOARD_MEMBER", "MEMBER"},
    },
    "manage_members": {
        "name": "Manage Members",
        "category": "Members",
        "description": "Full member write access (implies add/edit/transfer/groups).",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": [
            "view_members", "add_members", "edit_members", "export_members",
            "transfer_members", "process_transfers", "manage_baptisms",
            "manage_departments", "manage_families", "manage_care_groups", "manage_leadership",
            "manage_spiritual_gifts", "view_member_records", "manage_member_records",
            "manage_member_configuration", "manage_occupations", "manage_member_lookups",
        ],
    },
    "manage_member_configuration": {
        "name": "Manage Member Configuration",
        "category": "Members",
        "description": "Open the Administration configuration hub for occupations and form lists.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_members", "manage_occupations", "manage_member_lookups"],
    },
    "manage_occupations": {
        "name": "Manage Occupations",
        "category": "Members",
        "description": "Create and edit church occupation lists used on member profiles.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_members"],
    },
    "manage_member_lookups": {
        "name": "Manage Member Lists",
        "category": "Members",
        "description": "Update membership status, gender, marital status, and record type dropdowns.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_members"],
    },
    "add_members": {
        "name": "Add Members",
        "category": "Members",
        "description": "Create new member records.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_members"],
    },
    "edit_members": {
        "name": "Edit Members",
        "category": "Members",
        "description": "Update existing member profiles and status.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_members"],
    },
    "export_members": {
        "name": "Export Members",
        "category": "Members",
        "description": "Download member lists and pastoral data exports.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_members"],
    },
    "transfer_members": {
        "name": "Request Member Transfers",
        "category": "Members",
        "description": "Initiate member transfer requests.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_members"],
    },
    "process_transfers": {
        "name": "Process Member Transfers",
        "category": "Members",
        "description": "Approve, complete, or reject member transfers.",
        "default_roles": _ROLE_LEADERSHIP,
        "implies": ["view_members"],
    },
    "manage_baptisms": {
        "name": "Manage Baptisms",
        "category": "Members",
        "description": "Record and maintain baptism register entries.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_members"],
    },
    "manage_departments": {
        "name": "Manage Departments",
        "category": "Members",
        "description": "Create and edit church departments.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_members"],
    },
    "manage_families": {
        "name": "Manage Families",
        "category": "Members",
        "description": "Create and edit family households.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_members"],
    },
    "manage_care_groups": {
        "name": "Manage Care Groups",
        "category": "Members",
        "description": "Create location care groups and pair members one-to-one inside a group.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_members"],
    },
    "manage_leadership": {
        "name": "Manage Leadership Roles",
        "category": "Members",
        "description": "Assign church leadership positions.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_members"],
    },
    "manage_spiritual_gifts": {
        "name": "Manage Spiritual Gifts",
        "category": "Members",
        "description": "Maintain spiritual gift catalogs and member gifts.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_members"],
    },
    "view_member_records": {
        "name": "View Member Records",
        "category": "Members",
        "description": "Read pastoral and disciplinary member records.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY", "BOARD_MEMBER"},
        "implies": ["view_members"],
    },
    "manage_member_records": {
        "name": "Manage Member Records",
        "category": "Members",
        "description": "Create and edit pastoral member records.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_member_records"],
    },

    # ── Meetings (6) ──────────────────────────────────────────────
    "view_meetings": {
        "name": "View Meetings",
        "category": "Meetings",
        "description": "Search and read meeting minutes, decisions, and attachments.",
        "default_roles": _ROLE_READ,
    },
    "manage_meetings": {
        "name": "Manage Meetings",
        "category": "Meetings",
        "description": "Schedule meetings, draft minutes, record attendance and decisions.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_meetings", "manage_attendance", "submit_minutes"],
    },
    "manage_attendance": {
        "name": "Manage Meeting Attendance",
        "category": "Meetings",
        "description": "Record attendance for scheduled meetings.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_meetings"],
    },
    "submit_minutes": {
        "name": "Submit Meeting Minutes",
        "category": "Meetings",
        "description": "Submit drafted minutes for approval.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_meetings"],
    },
    "approve_minutes": {
        "name": "Approve Meeting Minutes",
        "category": "Meetings",
        "description": "Review and approve submitted meeting minutes.",
        "default_roles": _ROLE_LEADERSHIP,
        "implies": ["view_meetings"],
    },
    "export_minutes": {
        "name": "Export Meeting Minutes",
        "category": "Meetings",
        "description": "Download or print approved minutes packages.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_meetings"],
    },

    # ── Finance / Transactions (14) ───────────────────────────────
    "view_transactions": {
        "name": "View Transactions",
        "category": "Finance",
        "description": "Browse transaction lists and receipts.",
        "default_roles": _ROLE_ALL_STAFF | {"BOARD_MEMBER"},
    },
    "manage_finances": {
        "name": "Manage Finances",
        "category": "Finance",
        "description": (
            "Legacy finance ops gate (implies receipts, expenses, ledgers). "
            "Not granted to SECRETARY by default; treasury roles keep receipt/expense posting."
        ),
        "default_roles": _ROLE_TREASURY_OPS | {
            "UNION_ADMIN",
            "ZONE_DIRECTOR",
            "LOCAL_PASTOR",
        },
        "implies": [
            "view_transactions", "manage_receipts", "manage_expenses",
            "view_ledger", "manage_ledger_entries", "manage_gl_categories",
            "manage_chart_of_accounts", "view_budgets", "manage_budgets",
            "view_giving", "manage_giving", "view_remittance", "manage_settlements",
            "view_welfare", "manage_welfare_cases", "view_audit_log",
            "view_pending_approvals", "view_reconciliation", "view_dashboard_finance",
            "export_transactions", "export_budgets",     "export_giving",
            "view_contribution_reports", "manage_contribution_campaigns", "record_contributions",
            "view_own_contributions",
        ],
    },
    "manage_receipts": {
        "name": "Record Receipts",
        "category": "Finance",
        "description": "Record tithes, offerings, and other receipts.",
        "default_roles": _ROLE_TREASURY_OPS | {"LOCAL_PASTOR"},
        "implies": ["view_transactions"],
    },
    "manage_expenses": {
        "name": "Record Expenses",
        "category": "Finance",
        "description": "Record church expenses.",
        "default_roles": _ROLE_TREASURY_OPS | {"LOCAL_PASTOR"},
        "implies": ["view_transactions"],
    },
    "view_pending_approvals": {
        "name": "View Pending Approvals",
        "category": "Finance",
        "description": "See the pending transaction approval queue.",
        "default_roles": _ROLE_ALL_STAFF | {"BOARD_MEMBER"},
        "implies": ["view_transactions"],
    },
    "approve_transactions": {
        "name": "Approve Transactions",
        "category": "Finance",
        "description": "Approve or reject pending financial transactions.",
        "default_roles": _ROLE_JOURNAL_APPROVE,
        "implies": [
            "view_transactions", "view_pending_approvals", "void_transactions",
            "reject_transactions", "manage_working_day", "lock_periods",
            "approve_welfare", "disburse_welfare",
        ],
    },
    "create_adjustment_journals": {
        "name": "Create Adjustment Journals",
        "category": "Finance",
        "description": (
            "Post manual correction journals (church-scoped). "
            "Remittance clearing accounts are blocked."
        ),
        "default_roles": _ROLE_TREASURY_OPS | {"LOCAL_PASTOR"},
        "implies": ["view_transactions"],
    },
    "approve_adjustment_journals": {
        "name": "Approve Adjustment Journals",
        "category": "Finance",
        "description": "Approve manual correction journals (checker).",
        "default_roles": _ROLE_JOURNAL_APPROVE,
        "implies": ["view_pending_approvals", "view_transactions"],
    },
    "reject_transactions": {
        "name": "Reject Transactions",
        "category": "Finance",
        "description": "Reject pending financial transactions.",
        "default_roles": _ROLE_JOURNAL_APPROVE,
        "implies": ["view_pending_approvals"],
    },
    "void_transactions": {
        "name": "Void Transactions",
        "category": "Finance",
        "description": "Void approved financial transactions.",
        "default_roles": _ROLE_JOURNAL_APPROVE,
        "implies": ["view_transactions"],
    },
    "view_reconciliation": {
        "name": "View Bank Reconciliation",
        "category": "Finance",
        "description": "View bank reconciliation worksheets.",
        "default_roles": _ROLE_DEEP_FINANCE_READ,
    },
    "manage_reconciliation": {
        "name": "Manage Bank Reconciliation",
        "category": "Finance",
        "description": "Create and update bank reconciliations.",
        "default_roles": _ROLE_TREASURY_OPS | {"LOCAL_PASTOR"},
        "implies": ["view_reconciliation"],
    },
    "finalize_reconciliation": {
        "name": "Finalize Bank Reconciliation",
        "category": "Finance",
        "description": "Finalize and lock a completed reconciliation.",
        "default_roles": _ROLE_JOURNAL_APPROVE | {"TREASURY"},
        "implies": ["manage_reconciliation"],
    },
    "view_audit_log": {
        "name": "View Finance Audit Log",
        "category": "Finance",
        "description": "Review financial audit trail events.",
        "default_roles": _ROLE_JOURNAL_APPROVE | {"TREASURY", "BOARD_MEMBER", "DISTRICT_TREASURY"},
    },
    "manage_working_day": {
        "name": "Manage Working Day",
        "category": "Finance",
        "description": "Open and close the church business day.",
        "default_roles": _ROLE_JOURNAL_APPROVE,
    },
    "lock_periods": {
        "name": "Lock Financial Periods",
        "category": "Finance",
        "description": "Lock monthly financial periods.",
        "default_roles": _ROLE_JOURNAL_APPROVE,
    },
    "unlock_periods": {
        "name": "Unlock Financial Periods",
        "category": "Finance",
        "description": "Unlock previously locked periods.",
        "default_roles": _ROLE_POLICY,
    },
    "run_cutoff": {
        "name": "Run Monthly Cut-off",
        "category": "Finance",
        "description": "Generate monthly remittance cut-off summaries.",
        "default_roles": _ROLE_FINANCE_POST,
        "implies": ["view_transactions"],
    },
    "export_transactions": {
        "name": "Export Transactions",
        "category": "Finance",
        "description": "Export transaction registers to CSV/Excel.",
        "default_roles": _ROLE_JOURNAL_APPROVE | {"TREASURY", "DISTRICT_TREASURY"},
        "implies": ["view_transactions"],
    },

    # ── Ledger (6) ────────────────────────────────────────────────
    "view_ledger": {
        "name": "View Ledger",
        "category": "Ledger",
        "description": "Browse general ledger entries and category reports.",
        "default_roles": _ROLE_DEEP_FINANCE_READ,
    },
    "manage_ledger_entries": {
        "name": "Post Ledger Entries",
        "category": "Ledger",
        "description": "Create and confirm category-driven GL journal entries.",
        "default_roles": _ROLE_FINANCE_POST,
        "implies": ["view_ledger"],
    },
    "manage_gl_categories": {
        "name": "Manage GL Categories",
        "category": "Ledger",
        "description": "Create and edit ledger posting category templates.",
        "default_roles": _ROLE_TREASURY_OPS | {"LOCAL_PASTOR"},
        "implies": ["view_ledger"],
    },
    "manage_chart_of_accounts": {
        "name": "Manage Chart of Accounts",
        "category": "Ledger",
        "description": "Create and edit GL accounts for the church chart of accounts.",
        "default_roles": _ROLE_TREASURY_OPS | {"LOCAL_PASTOR"},
        "implies": ["view_ledger"],
    },
    "export_ledger": {
        "name": "Export Ledger",
        "category": "Ledger",
        "description": "Export GL registers and category summaries.",
        "default_roles": _ROLE_JOURNAL_APPROVE | {"TREASURY", "DISTRICT_TREASURY"},
        "implies": ["view_ledger"],
    },
    "view_trial_balance": {
        "name": "View Trial Balance",
        "category": "Ledger",
        "description": "Access trial balance and account balances.",
        "default_roles": _ROLE_DEEP_FINANCE_READ,
        "implies": ["view_ledger"],
    },

    # ── Remittance (8) ────────────────────────────────────────────
    "view_remittance": {
        "name": "View Remittance",
        "category": "Remittance",
        "description": "View remittance policies and settlement summaries.",
        "default_roles": _ROLE_ALL_STAFF | {"BOARD_MEMBER"},
    },
    "manage_remittance_policy": {
        "name": "Manage Remittance Policies",
        "category": "Remittance",
        "description": "Configure retain and remit percentages per hierarchy level.",
        "default_roles": _ROLE_POLICY,
        "implies": ["view_remittance"],
    },
    "manage_settlements": {
        "name": "Manage Settlements",
        "category": "Remittance",
        "description": "Create and edit remittance settlement batches.",
        "default_roles": _ROLE_TREASURY_OPS | {"LOCAL_PASTOR"},
        "implies": ["view_remittance"],
    },
    "post_settlements": {
        "name": "Post Settlements",
        "category": "Remittance",
        "description": "Post settlement batches to the ledger and confirm district inbound remittances.",
        "default_roles": _ROLE_TREASURY_OPS | {"LOCAL_PASTOR", "DISTRICT_TREASURY"},
        "implies": ["manage_settlements"],
    },
    "view_welfare": {
        "name": "View Welfare Cases",
        "category": "Remittance",
        "description": "Browse welfare case records.",
        "default_roles": _ROLE_ALL_STAFF | {"BOARD_MEMBER"},
    },
    "manage_welfare_cases": {
        "name": "Manage Welfare Cases",
        "category": "Remittance",
        "description": "Create and update welfare assistance cases.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY", "TREASURY"},
        "implies": ["view_welfare"],
    },
    "approve_welfare": {
        "name": "Approve Welfare Cases",
        "category": "Remittance",
        "description": "Approve welfare requests for disbursement.",
        "default_roles": _ROLE_LEADERSHIP,
        "implies": ["view_welfare"],
    },
    "disburse_welfare": {
        "name": "Disburse Welfare",
        "category": "Remittance",
        "description": "Record welfare disbursement payments.",
        "default_roles": _ROLE_TREASURY_OPS | {"LOCAL_PASTOR"},
        "implies": ["view_welfare"],
    },

    # ── Payroll (8) ───────────────────────────────────────────────
    "view_payroll": {
        "name": "View Payroll",
        "category": "Payroll",
        "description": "View payroll dashboard and run summaries.",
        "default_roles": _ROLE_TREASURY_OPS | {"LOCAL_PASTOR", "DISTRICT_TREASURY", "BOARD_MEMBER"},
    },
    "manage_payroll": {
        "name": "Manage Payroll",
        "category": "Payroll",
        "description": "Maintain employees, compensation, and prepare payroll runs.",
        "default_roles": _ROLE_TREASURY_OPS,
        "implies": ["view_payroll", "export_payroll"],
    },
    "approve_payroll": {
        "name": "Approve Payroll",
        "category": "Payroll",
        "description": "Approve calculated payroll runs before posting.",
        "default_roles": _ROLE_LEADERSHIP,
        "implies": ["view_payroll"],
    },
    "post_payroll": {
        "name": "Post Payroll",
        "category": "Payroll",
        "description": "Post approved payroll to the general ledger.",
        "default_roles": _ROLE_TREASURY_OPS,
        "implies": ["view_payroll"],
    },
    "pay_payroll": {
        "name": "Pay Payroll",
        "category": "Payroll",
        "description": "Record bank payment for posted payroll runs.",
        "default_roles": _ROLE_TREASURY_OPS,
        "implies": ["view_payroll"],
    },
    "view_payslips": {
        "name": "View Payslips",
        "category": "Payroll",
        "description": "View own payslips via employee self-service.",
        "default_roles": _ROLE_ALL_STAFF | {"MEMBER"},
    },
    "manage_payroll_policy": {
        "name": "Manage Payroll Policies",
        "category": "Payroll",
        "description": "Configure PAYE bands and statutory contribution rules.",
        "default_roles": _ROLE_POLICY,
        "implies": ["view_payroll"],
    },
    "export_payroll": {
        "name": "Export Payroll",
        "category": "Payroll",
        "description": "Export payroll registers and statutory filings.",
        "default_roles": _ROLE_TREASURY_OPS | {"LOCAL_PASTOR"},
        "implies": ["view_payroll"],
    },

    # ── Assets (6) ────────────────────────────────────────────────
    "view_assets": {
        "name": "View Fixed Assets",
        "category": "Assets",
        "description": "Browse the fixed asset register.",
        "default_roles": _ROLE_ALL_STAFF | {"BOARD_MEMBER"},
    },
    "manage_assets": {
        "name": "Manage Fixed Assets",
        "category": "Assets",
        "description": "Create and maintain fixed asset records and maintenance logs.",
        "default_roles": _ROLE_TREASURY_OPS | {"SECRETARY"},
        "implies": ["view_assets", "export_assets"],
    },
    "approve_assets": {
        "name": "Approve Fixed Assets",
        "category": "Assets",
        "description": "Approve asset acquisitions before they become active.",
        "default_roles": _ROLE_LEADERSHIP | {"TREASURY"},
        "implies": ["view_assets"],
    },
    "dispose_assets": {
        "name": "Dispose Fixed Assets",
        "category": "Assets",
        "description": "Record asset disposal and write-offs.",
        "default_roles": _ROLE_LEADERSHIP | {"TREASURY"},
        "implies": ["view_assets"],
    },
    "manage_asset_policy": {
        "name": "Manage Asset Policies",
        "category": "Assets",
        "description": "Configure depreciation methods, categories, and ledger posting.",
        "default_roles": _ROLE_TREASURY_OPS,
        "implies": ["view_assets"],
    },
    "export_assets": {
        "name": "Export Assets",
        "category": "Assets",
        "description": "Export fixed asset registers and depreciation reports.",
        "default_roles": _ROLE_TREASURY_OPS | {"SECRETARY", "LOCAL_PASTOR"},
        "implies": ["view_assets"],
    },

    # ── Budgets (5) ───────────────────────────────────────────────
    "view_budgets": {
        "name": "View Budgets",
        "category": "Budgets",
        "description": "View church budget plans and variance.",
        "default_roles": _ROLE_ALL_STAFF | {"BOARD_MEMBER"},
    },
    "manage_budgets": {
        "name": "Manage Budgets",
        "category": "Budgets",
        "description": "Create and edit budget lines.",
        "default_roles": _ROLE_TREASURY_OPS | {"LOCAL_PASTOR", "DISTRICT_PASTOR"},
        "implies": ["view_budgets"],
    },
    "approve_budgets": {
        "name": "Approve Budgets",
        "category": "Budgets",
        "description": "Approve annual or departmental budgets.",
        "default_roles": _ROLE_LEADERSHIP,
        "implies": ["view_budgets"],
    },
    "lock_budgets": {
        "name": "Lock Budgets",
        "category": "Budgets",
        "description": "Lock approved budgets against further edits.",
        "default_roles": _ROLE_LEADERSHIP,
        "implies": ["view_budgets"],
    },
    "export_budgets": {
        "name": "Export Budgets",
        "category": "Budgets",
        "description": "Export budget vs actual reports.",
        "default_roles": _ROLE_LEADERSHIP | {"TREASURY"},
        "implies": ["view_budgets"],
    },

    # ── Giving (4) ────────────────────────────────────────────────
    "view_giving": {
        "name": "View Giving",
        "category": "Giving",
        "description": "View member giving statements and summaries.",
        "default_roles": _ROLE_DEEP_FINANCE_READ,
    },
    "manage_giving": {
        "name": "Manage Giving Statements",
        "category": "Giving",
        "description": "Generate and manage member giving statements.",
        "default_roles": _ROLE_TREASURY_OPS | {"SECRETARY", "LOCAL_PASTOR"},
        "implies": ["view_giving"],
    },
    "view_own_giving": {
        "name": "View Own Giving",
        "category": "Giving",
        "description": "Members may view their personal giving history.",
        "default_roles": _ROLE_ALL_STAFF | {"BOARD_MEMBER", "MEMBER"},
    },
    "export_giving": {
        "name": "Export Giving",
        "category": "Giving",
        "description": "Export giving statements and donor summaries.",
        "default_roles": _ROLE_JOURNAL_APPROVE | {"TREASURY", "DISTRICT_TREASURY"},
        "implies": ["view_giving"],
    },

    # ── Contribution campaigns (4) ────────────────────────────────
    "view_contribution_reports": {
        "name": "View Contribution Campaigns",
        "category": "Giving",
        "description": "View contribution campaign progress and member participation.",
        "default_roles": _ROLE_DEEP_FINANCE_READ,
    },
    "manage_contribution_campaigns": {
        "name": "Manage Contribution Campaigns",
        "category": "Giving",
        "description": "Create, open, close, and configure contribution campaigns.",
        "default_roles": _ROLE_TREASURY_OPS | {"SECRETARY", "LOCAL_PASTOR"},
        "implies": ["view_contribution_reports"],
    },
    "record_contributions": {
        "name": "Record Campaign Contributions",
        "category": "Giving",
        "description": "Record member gifts against open contribution campaigns.",
        "default_roles": _ROLE_TREASURY_OPS | {"SECRETARY"},
        "implies": ["view_contribution_reports"],
    },
    "view_own_contributions": {
        "name": "View Own Campaign Contributions",
        "category": "Giving",
        "description": "Members may view their contribution campaign history on the portal.",
        "default_roles": _ROLE_ALL_STAFF | {"BOARD_MEMBER", "MEMBER"},
    },

    # ── Announcements (5) ─────────────────────────────────────────
    "view_announcements": {
        "name": "View Announcements",
        "category": "Announcements",
        "description": "Browse published announcements and calendar.",
        "default_roles": _ROLE_ALL_STAFF | {"BOARD_MEMBER", "MEMBER"},
    },
    "create_announcements": {
        "name": "Create Announcements",
        "category": "Announcements",
        "description": "Draft and submit church announcements for approval.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY", "MEMBER"},
        "implies": ["view_announcements"],
    },
    "approve_announcements": {
        "name": "Approve Announcements",
        "category": "Announcements",
        "description": "Approve or reject church announcements before publishing.",
        "default_roles": _ROLE_LEADERSHIP,
        "implies": ["view_announcements"],
    },
    "archive_announcements": {
        "name": "Archive Announcements",
        "category": "Announcements",
        "description": "Archive or unpublish announcements.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_announcements"],
    },
    "export_announcements": {
        "name": "Export Announcements",
        "category": "Announcements",
        "description": "Export announcement archives.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_announcements"],
    },

    # ── Member portal (pastoral inbox) ────────────────────────────
    "view_portal_submissions": {
        "name": "View Portal Submissions",
        "category": "Member Portal",
        "description": "Read prayer requests and thanksgiving/testimony from the member portal.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
    },
    "manage_portal_submissions": {
        "name": "Manage Portal Submissions",
        "category": "Member Portal",
        "description": "Mark portal prayer and praise submissions as reviewed.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_portal_submissions"],
    },

    # ── Church History (2) ────────────────────────────────────────
    "view_church_history": {
        "name": "View Church History",
        "category": "Church History",
        "description": "Browse institutional church history and milestones.",
        "default_roles": _ROLE_READ,
    },
    "manage_church_history": {
        "name": "Manage Church History",
        "category": "Church History",
        "description": "Create and edit church history chronicle entries.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY"},
        "implies": ["view_church_history"],
    },

    # ── Reports (8) ───────────────────────────────────────────────
    "view_reports": {
        "name": "View Reports",
        "category": "Reports",
        "description": "Access the report center catalog.",
        "default_roles": _ROLE_READ,
    },
    "view_member_reports": {
        "name": "View Member Reports",
        "category": "Reports",
        "description": "Run membership analytics reports.",
        "default_roles": _ROLE_LEADERSHIP | {"SECRETARY", "BOARD_MEMBER"},
        "implies": ["view_reports"],
    },
    "view_finance_reports": {
        "name": "View Finance Reports",
        "category": "Reports",
        "description": "Run financial analytics reports.",
        "default_roles": _ROLE_ALL_STAFF | {"BOARD_MEMBER"},
        "implies": ["view_reports"],
    },
    "view_hierarchy_reports": {
        "name": "View Hierarchy Reports",
        "category": "Reports",
        "description": "Run district/zone/conference roll-up reports.",
        "default_roles": _ROLE_HIERARCHY | {"BOARD_MEMBER", "DISTRICT_TREASURY"},
        "implies": ["view_reports"],
    },
    "run_advanced_reports": {
        "name": "Run Advanced Reports",
        "category": "Reports",
        "description": "Access advanced / feature-gated analytics.",
        "default_roles": _ROLE_JOURNAL_APPROVE | {"TREASURY", "DISTRICT_TREASURY"},
        "implies": ["view_reports"],
    },
    "export_reports_csv": {
        "name": "Export Reports (CSV)",
        "category": "Reports",
        "description": "Download report results as CSV.",
        "default_roles": _ROLE_ALL_STAFF | {"BOARD_MEMBER"},
        "implies": ["view_reports"],
    },
    "export_reports_excel": {
        "name": "Export Reports (Excel)",
        "category": "Reports",
        "description": "Download report results as Excel.",
        "default_roles": _ROLE_ALL_STAFF | {"BOARD_MEMBER"},
        "implies": ["view_reports"],
    },
    "export_reports_pdf": {
        "name": "Export Reports (PDF)",
        "category": "Reports",
        "description": "Download report results as PDF.",
        "default_roles": _ROLE_ALL_STAFF | {"BOARD_MEMBER"},
        "implies": ["view_reports"],
    },

    # ── Organization (8) ──────────────────────────────────────────
    "view_all_churches": {
        "name": "View All Churches",
        "category": "Organization",
        "description": "Switch church context and view hierarchy-wide data.",
        "default_roles": _ROLE_HIERARCHY | {"DISTRICT_TREASURY"},
    },
    "switch_church_context": {
        "name": "Switch Church Context",
        "category": "Organization",
        "description": "Change the active church in the UI.",
        "default_roles": _ROLE_HIERARCHY | {"DISTRICT_TREASURY"},
        "implies": ["view_all_churches"],
    },
    "manage_organization": {
        "name": "Manage Organization",
        "category": "Organization",
        "description": "Create and edit conference, zone, district, and church records.",
        "default_roles": _ROLE_HIERARCHY,
        "implies": [
            "view_all_churches", "manage_conferences", "manage_zones",
            "manage_districts", "manage_churches", "onboard_churches",
        ],
    },
    "manage_conferences": {
        "name": "Manage Conferences",
        "category": "Organization",
        "description": "Create and edit conference records.",
        "default_roles": _ROLE_POLICY | {"GENERAL_OVERSEER"},
        "implies": ["view_all_churches"],
    },
    "manage_zones": {
        "name": "Manage Zones",
        "category": "Organization",
        "description": "Create and edit zone records.",
        "default_roles": _ROLE_HIERARCHY,
        "implies": ["view_all_churches"],
    },
    "manage_districts": {
        "name": "Manage Districts",
        "category": "Organization",
        "description": "Create and edit district records.",
        "default_roles": _ROLE_HIERARCHY,
        "implies": ["view_all_churches"],
    },
    "manage_churches": {
        "name": "Manage Churches",
        "category": "Organization",
        "description": "Create and edit church records.",
        "default_roles": _ROLE_HIERARCHY,
        "implies": ["view_all_churches"],
    },
    "onboard_churches": {
        "name": "Onboard Churches",
        "category": "Organization",
        "description": "Run full hierarchy church onboarding.",
        "default_roles": _ROLE_HIERARCHY,
        "implies": ["manage_churches"],
    },

    # ── Administration / Users (6) ────────────────────────────────
    "manage_users": {
        "name": "Manage Users",
        "category": "Administration",
        "description": "Invite users, assign roles, and activate or deactivate accounts.",
        "default_roles": _ROLE_LEADERSHIP,
        "implies": ["invite_users", "assign_roles", "deactivate_users", "view_activity_logs"],
    },
    "invite_users": {
        "name": "Invite Users",
        "category": "Administration",
        "description": "Send institution user invitations.",
        "default_roles": _ROLE_LEADERSHIP,
    },
    "assign_roles": {
        "name": "Assign User Roles",
        "category": "Administration",
        "description": "Change roles for managed users.",
        "default_roles": _ROLE_LEADERSHIP,
    },
    "deactivate_users": {
        "name": "Activate / Deactivate Users",
        "category": "Administration",
        "description": "Enable or disable institution user accounts.",
        "default_roles": _ROLE_LEADERSHIP,
    },
    "view_activity_logs": {
        "name": "View Activity Logs",
        "category": "Administration",
        "description": "Review login, role change, and account audit events.",
        "default_roles": _ROLE_LEADERSHIP,
    },
    "impersonate_users": {
        "name": "Impersonate Users",
        "category": "Administration",
        "description": "Temporarily act as another institution user (audited).",
        "default_roles": _ROLE_POLICY,
    },

    # ── Permissions (4) ───────────────────────────────────────────
    "manage_permissions": {
        "name": "Manage Permissions",
        "category": "Administration",
        "description": "Edit the role-permission matrix and user permission overrides.",
        "default_roles": _ROLE_POLICY,
        "implies": ["manage_overrides", "view_permission_audit", "export_permission_matrix"],
    },
    "manage_overrides": {
        "name": "Manage Permission Overrides",
        "category": "Administration",
        "description": "Grant or deny per-user permission overrides.",
        "default_roles": _ROLE_POLICY,
    },
    "view_permission_audit": {
        "name": "View Permission Audit",
        "category": "Administration",
        "description": "Review permission matrix and override audit history.",
        "default_roles": _ROLE_POLICY | {"DISTRICT_PASTOR"},
    },
    "export_permission_matrix": {
        "name": "Export Permission Matrix",
        "category": "Administration",
        "description": "Download the role-permission matrix as CSV.",
        "default_roles": _ROLE_POLICY,
    },

    # ── Dashboard (3) ─────────────────────────────────────────────
    "view_dashboard": {
        "name": "View Dashboard",
        "category": "Dashboard",
        "description": "Access the main church dashboard home.",
        "default_roles": _ROLE_ALL_STAFF | {"BOARD_MEMBER", "MEMBER"},
    },
    "view_dashboard_finance": {
        "name": "View Finance Dashboard Widgets",
        "category": "Dashboard",
        "description": "See finance KPIs and cut-off widgets on the dashboard.",
        "default_roles": _ROLE_ALL_STAFF | {"BOARD_MEMBER"},
    },
    "view_dashboard_admin": {
        "name": "View Admin Dashboard Widgets",
        "category": "Dashboard",
        "description": "See leadership/admin command-center widgets.",
        "default_roles": _ROLE_LEADERSHIP,
    },

    # ── Enterprise controls (Phase 1 audit; later risk/approvals) ─
    "view_enterprise_controls": {
        "name": "View Enterprise Controls Summary",
        "category": "Controls",
        "description": "See high-level enterprise control counts. Does not grant posting or journal approval.",
        "default_roles": _ROLE_ENTERPRISE_CONTROLS,
    },
    "view_enterprise_audit": {
        "name": "View Enterprise Audit Events",
        "category": "Controls",
        "description": "Search and open detailed enterprise audit events in managed churches.",
        "default_roles": _ROLE_ENTERPRISE_AUDIT,
    },
    "export_enterprise_audit": {
        "name": "Export Enterprise Audit Events",
        "category": "Controls",
        "description": "Download scoped enterprise audit events as CSV.",
        "default_roles": _ROLE_JOURNAL_APPROVE | {"TREASURY", "DISTRICT_TREASURY"},
        "implies": ["view_enterprise_audit"],
    },
    "view_approval_cases": {
        "name": "View Approval Cases",
        "category": "Controls",
        "description": (
            "See HTTP pending-queue maker-checker cases in managed churches. "
            "Does not grant posting, receipt management, or journal approval."
        ),
        "default_roles": _ROLE_ALL_STAFF | {"BOARD_MEMBER"},
        "implies": ["view_pending_approvals"],
    },
    "manage_approval_policy": {
        "name": "Manage Journal Approval Policy",
        "category": "Controls",
        "description": (
            "Set required HTTP checker steps (default one). Does not change "
            "TreasuryApprovalPolicy, receipt auto-approve, posting, or journal approval."
        ),
        "default_roles": _ROLE_POLICY,
    },
    "manage_approval_delegations": {
        "name": "Manage Approval Delegations",
        "category": "Controls",
        "description": (
            "Grant time-bounded journal approval delegation within church scope. "
            "Does not imply approve_transactions, posting, or receipt management."
        ),
        "default_roles": _ROLE_JOURNAL_APPROVE,
    },
    "view_risk_alerts": {
        "name": "View Risk Alerts",
        "category": "Controls",
        "description": (
            "See deterministic financial risk alerts in managed churches. "
            "Does not grant posting, receipt management, or journal approval."
        ),
        "default_roles": _ROLE_ENTERPRISE_AUDIT,
    },
    "review_risk_alerts": {
        "name": "Review Risk Alerts",
        "category": "Controls",
        "description": (
            "Confirm or dismiss risk alerts. Does not approve, reject, or post journals."
        ),
        "default_roles": _ROLE_JOURNAL_APPROVE | {"TREASURY"},
    },
    "manage_risk_policy": {
        "name": "Manage Risk Policy",
        "category": "Controls",
        "description": (
            "Edit detection thresholds. Does not change TreasuryApprovalPolicy or "
            "block receipt auto-approve."
        ),
        "default_roles": _ROLE_POLICY,
    },
}


def registry_default_roles(codename):
    meta = PERMISSION_REGISTRY.get(codename, {})
    return set(meta.get("default_roles", set()))


def registry_implies(codename):
    return list(PERMISSION_REGISTRY.get(codename, {}).get("implies", []))


def registry_conflicts(codename):
    return list(PERMISSION_REGISTRY.get(codename, {}).get("conflicts_with", []))


def registry_count():
    return len(PERMISSION_REGISTRY)
