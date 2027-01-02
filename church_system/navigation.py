"""
Central navigation registry for ChurchHub.

Top bar: ChurchHub brand + utilities.
Menu bar: Home, Members, Finance, Reports, Church Life, Organization, Administration.

Internal menu ids (people, communications, settings) stay stable for badges and CSS.
"""

from accounts.models import UserRole

from permissions.checks import (
    can_approve_announcements,
    can_approve_minutes,
    can_archive_announcements,
    can_create_announcements,
    can_add_members,
    can_invite_users,
    can_manage_asset_policy,
    can_manage_assets,
    can_manage_baptisms,
    can_manage_contribution_campaigns,
    can_manage_budgets,
    can_manage_church_history,
    can_manage_departments,
    can_manage_expenses,
    can_manage_care_groups,
    can_manage_families,
    can_manage_finances,
    can_manage_giving,
    can_manage_gl_categories,
    can_manage_institution_branding,
    can_manage_system_settings,
    can_manage_leadership,
    can_create_adjustment_journals,
    can_manage_ledger_entries,
    can_manage_meetings,
    can_manage_members,
    can_manage_organization,
    can_manage_overrides,
    can_manage_payroll,
    can_manage_payroll_policy,
    can_manage_permissions,
    can_manage_receipts,
    can_record_contributions,
    can_manage_reconciliation,
    can_record_cash_counts,
    can_view_cash_counts,
    can_manage_remittance_policy,
    can_manage_settlements,
    can_manage_spiritual_gifts,
    can_manage_member_configuration,
    can_manage_member_lookups,
    can_manage_occupations,
    can_manage_users,
    can_manage_welfare_cases,
    can_manage_working_day,
    can_onboard_churches,
    can_run_cutoff,
    can_transfer_members,
    can_view_activity_logs,
    can_view_all_churches,
    can_view_announcements,
    can_view_assets,
    can_view_audit_log,
    can_view_budgets,
    can_view_contribution_reports,
    can_view_church_history,
    can_view_dashboard_finance,
    can_view_enterprise_audit,
    can_view_enterprise_controls,
    can_view_approval_cases,
    can_manage_approval_policy,
    can_manage_approval_delegations,
    can_view_risk_alerts,
    can_manage_risk_policy,
    can_view_finance_reports,
    can_view_giving,
    can_view_ledger,
    can_view_meetings,
    can_view_member_records,
    can_view_members,
    can_view_own_payslips,
    can_view_payroll,
    can_view_pending_approvals,
    can_view_permission_audit,
    can_view_reconciliation,
    can_view_remittance,
    can_view_reports,
    can_view_transactions,
    can_view_welfare,
)
from permissions.superadmin import is_superadmin
from sitecontrol.services import church_has_feature
from sitecontrol.registration_services import institution_invites_allowed, institution_onboarding_allowed
from reports.registry import REPORT_CATALOG


def _church_feature(church, feature, user=None):
    if user and is_superadmin(user):
        return True
    # Fail closed: without church context, gated features are unavailable.
    if not church:
        return False
    return church_has_feature(church, feature)


def _can_access_work_inbox(user):
    """Matches dashboard.views.work_inbox (staff only, not portal or member portal users)."""
    if not user.is_authenticated:
        return False
    if getattr(user, "is_platform_user", False):
        return False
    return getattr(user, "role", None) != UserRole.MEMBER


def _can_view_remittance_desk(user):
    """Matches dashboard.views.cutoff GET gate."""
    return (
        can_manage_finances(user)
        or can_run_cutoff(user)
        or can_view_dashboard_finance(user)
    )


def _can_access_remittance_policy_index(user):
    """Matches remittance.views._finance_or_policy (GET policy desk)."""
    return (
        can_manage_finances(user)
        or can_manage_settlements(user)
        or can_manage_remittance_policy(user)
    )


def _can_view_settlement_desk(user):
    """Matches remittance.views._can_view_settlements."""
    return (
        can_manage_finances(user)
        or can_manage_settlements(user)
        or can_manage_remittance_policy(user)
        or can_view_remittance(user)
    )


def _item(label, url_name="", icon="", report_key="", query=""):
    return {
        "label": label,
        "url_name": url_name,
        "icon": icon,
        "report_key": report_key,
        "query": query,
    }


def _link(menu_id, label, icon, url_name):
    return {"type": "link", "id": menu_id, "label": label, "icon": icon, "url_name": url_name}


def _dropdown(menu_id, label, icon, sections=None, items=None, url_name=""):
    entry = {"type": "dropdown", "id": menu_id, "label": label, "icon": icon}
    if sections:
        entry["sections"] = sections
    if items:
        entry["items"] = items
    if url_name:
        entry["url_name"] = url_name
    return entry


def _section(title, items, theme="default", zone="records"):
    """zone: operations = daily workflows; records = GL, planning, programs (Finance mega menu)."""
    return {"title": title, "theme": theme, "items": items, "zone": zone}


# Reports listed first in the Reports mega menu (remaining catalog entries follow, sorted by name).
NAV_REPORTS_FEATURED_MEMBERSHIP = (
    "member_summary",
    "transfer_report",
    "attendance_summary",
)
# Top nav: max 12 financial reports; full catalog stays in Report Center.
NAV_REPORTS_FEATURED_FINANCE = (
    "financial_summary",
    "tithe_report",
    "trial_balance",
    "income_statement",
    "balance_sheet",
    "budget_vs_actual",
    "general_ledger",
    "end_of_year_detailed",
    "cash_position",
    "welfare_register",
    "settlement_register",
    "payroll_summary",
)
NAV_REPORTS_FINANCE_NAV_MAX = 12


def _finance_landing_url(user):
    """Primary click target for the Finance top-level menu (like Members → directory)."""
    if can_manage_receipts(user):
        return "transactions:record_receipt"
    if can_view_transactions(user):
        return "transactions:transaction_list"
    if can_view_ledger(user):
        return "ledger:index"
    if can_view_pending_approvals(user):
        return "transactions:pending_approvals"
    return ""


def _can_access_finance(user):
    return (
        can_view_transactions(user)
        or can_manage_finances(user)
        or can_view_ledger(user)
        or can_view_budgets(user)
        or can_manage_budgets(user)
        or can_view_remittance(user)
        or can_manage_remittance_policy(user)
        or can_manage_settlements(user)
        or can_view_welfare(user)
        or can_view_payroll(user)
        or can_view_assets(user)
        or can_manage_payroll(user)
        or can_manage_assets(user)
        or can_manage_receipts(user)
        or can_manage_expenses(user)
        or can_view_pending_approvals(user)
        or can_view_reconciliation(user)
        or can_manage_reconciliation(user)
        or can_manage_ledger_entries(user)
        or can_manage_gl_categories(user)
        or can_manage_asset_policy(user)
    )


def _can_access_people(user):
    return (
        can_view_members(user)
        or can_manage_members(user)
        or can_add_members(user)
        or can_transfer_members(user)
        or can_manage_baptisms(user)
        or can_manage_departments(user)
        or can_manage_families(user)
        or can_manage_care_groups(user)
        or can_manage_leadership(user)
        or can_manage_spiritual_gifts(user)
        or can_view_member_records(user)
        or can_view_meetings(user)
        or can_manage_meetings(user)
    )


def _can_access_communications(user):
    return (
        can_view_announcements(user)
        or can_create_announcements(user)
        or can_approve_announcements(user)
        or can_view_church_history(user)
        or can_manage_church_history(user)
    )


def _can_access_reports(user):
    return (
        can_view_reports(user)
        or can_view_members(user)
        or can_manage_members(user)
        or can_view_finance_reports(user)
        or can_view_audit_log(user)
        or can_view_budgets(user)
        or can_view_giving(user)
        or can_manage_finances(user)
    )


def _can_access_financial_tools(user):
    return (
        can_view_finance_reports(user)
        or can_view_audit_log(user)
        or can_view_budgets(user)
        or can_view_giving(user)
    )


def _finance_sections(user, active_church=None):
    """Daily treasury first — most users post receipts more than they open the GL."""
    sections = []

    treasury_items = []
    if can_manage_receipts(user):
        treasury_items.append(_item("Record Receipt", "transactions:record_receipt", "bi-plus-circle"))
    if can_manage_expenses(user):
        treasury_items.append(_item("Record Expense", "transactions:record_expense", "bi-dash-circle"))
    if can_view_pending_approvals(user):
        treasury_items.append(_item("Pending Approvals", "transactions:pending_approvals", "bi-hourglass-split"))
    if can_view_transactions(user):
        treasury_items.append(_item("Transactions", "transactions:transaction_list", "bi-list-check"))
    if can_manage_working_day(user):
        treasury_items.append(_item("Working day", "transactions:period_list", "bi-calendar2-week"))
    if treasury_items:
        sections.append(_section("Daily treasury", treasury_items, "treasury", zone="operations"))

    planning_items = []
    if (
        (can_view_budgets(user) or can_manage_budgets(user))
        and _church_feature(active_church, "budgets", user)
    ):
        planning_items.append(_item("Budgets", "budgets:list", "bi-calculator"))
    if can_view_reconciliation(user) or can_manage_reconciliation(user):
        planning_items.append(_item("Bank Reconciliation", "transactions:reconciliation_list", "bi-bank"))
    if can_view_cash_counts(user) or can_record_cash_counts(user):
        planning_items.append(_item("Cash counts", "transactions:cash_count_list", "bi-cash-stack"))
    if planning_items:
        sections.append(_section("Planning & cash", planning_items, "planning", zone="operations"))

    if (
        _church_feature(active_church, "remittance", user)
        or can_manage_settlements(user)
    ) and (
        can_view_remittance(user)
        or can_manage_remittance_policy(user)
        or can_manage_settlements(user)
        or can_view_welfare(user)
    ):
        remittance_items = []
        if _can_access_remittance_policy_index(user) and _church_feature(
            active_church, "remittance", user
        ):
            remittance_items.append(_item("Remittance Policies", "remittance:index", "bi-percent"))
        if _can_view_remittance_desk(user):
            remittance_items.append(
                _item("Remittance desk", "dashboard:cutoff", "bi-calendar-check")
            )
        if _can_view_settlement_desk(user):
            remittance_items.append(
                _item("Settlement Desk", "remittance:settlements", "bi-arrow-up-right-circle")
            )
        if can_manage_finances(user) and _church_feature(active_church, "remittance", user):
            remittance_items.append(_item("Remittance Payment", "transactions:record_remittance", "bi-bank"))
        if (
            _can_access_remittance_policy_index(user)
            and _church_feature(active_church, "remittance", user)
        ):
            remittance_items.append(_item("Welfare", "remittance:welfare", "bi-heart-pulse"))
        if remittance_items:
            sections.append(_section("Remittance & welfare", remittance_items, "remittance", zone="operations"))

    if can_view_ledger(user) and _church_feature(active_church, "ledger", user):
        ledger_items = []
        if can_manage_ledger_entries(user):
            ledger_items.extend([
                _item("Journal Entry", "ledger:entry", "bi-journal-plus"),
                _item("Journals", "ledger:entries", "bi-journal-check"),
            ])
        ledger_items.append(_item("General Ledger", "ledger:index", "bi-journal-text"))
        ledger_items.append(_item("By Category", "ledger:category_report", "bi-bar-chart"))
        if can_view_ledger(user):
            ledger_items.append(_item("Chart of Accounts", "ledger:accounts", "bi-journal-bookmark"))
        if can_manage_gl_categories(user):
            ledger_items.append(_item("Posting Categories", "ledger:categories", "bi-tags"))
        if can_create_adjustment_journals(user):
            ledger_items.append(
                _item("Adjustment Journal", "transactions:adjustment_create", "bi-journal-richtext")
            )
        sections.append(_section("Books", ledger_items, "accounting", zone="records"))

    if (can_view_payroll(user) or can_manage_payroll(user)) and _church_feature(active_church, "payroll", user):
        payroll_items = [_item("Dashboard", "payroll:index", "bi-currency-exchange")]
        if can_manage_payroll(user):
            payroll_items.extend([
                _item("Employees", "payroll:employee_list", "bi-person-badge"),
                _item("Pay Runs", "payroll:run_list", "bi-calendar2-check"),
                _item("Roll-up", "payroll:hierarchy", "bi-bar-chart-steps"),
                _item("Policies", "payroll:policy_index", "bi-sliders"),
            ])
        sections.append(_section("Payroll", payroll_items, "payroll", zone="records"))

    if (
        can_view_assets(user) or can_manage_assets(user) or can_manage_asset_policy(user)
    ) and _church_feature(active_church, "assets", user):
        asset_items = [_item("Register", "assets:asset_list", "bi-box-seam")]
        if can_manage_assets(user):
            asset_items.extend([
                _item("New Asset", "assets:asset_create", "bi-plus-circle"),
                _item("Activity Log", "assets:activity_log", "bi-journal-text"),
            ])
        if can_manage_asset_policy(user):
            asset_items.extend([
                _item("Categories", "assets:category_list", "bi-tags"),
                _item("Depreciation", "assets:run_depreciation", "bi-calendar-month"),
                _item("Policy", "assets:policy_edit", "bi-sliders"),
            ])
        if can_view_all_churches(user):
            asset_items.append(_item("Roll-up", "assets:hierarchy", "bi-bar-chart-steps"))
        sections.append(_section("Fixed Assets", asset_items, "assets", zone="records"))

    giving_items = []
    if _church_feature(active_church, "contribution_campaigns", user) and (
        can_view_contribution_reports(user)
        or can_manage_contribution_campaigns(user)
        or can_record_contributions(user)
        or can_manage_finances(user)
    ):
        giving_items.append(_item("Contribution Campaigns", "contributions:campaign_list", "bi-bullseye"))
        if can_manage_contribution_campaigns(user) or can_manage_finances(user):
            giving_items.append(_item("New Campaign", "contributions:campaign_create", "bi-plus-circle"))
    if giving_items:
        sections.append(_section("Contribution campaigns", giving_items, "giving", zone="records"))

    return sections


def _people_sections(user):
    member_items = []
    if can_view_members(user) or can_manage_members(user):
        member_items.append(_item("Member Directory", "members:list", "bi-list-ul"))
    if can_add_members(user):
        member_items.append(_item("Add Member", "members:add", "bi-person-plus"))
    if can_view_members(user) or can_manage_members(user):
        member_items.append(_item("Visitors", "members:visitor_list", "bi-person-heart"))
        member_items.append(_item("Engagement review", "members:engagement_review", "bi-person-exclamation"))
    if can_transfer_members(user):
        member_items.append(_item("Transfers", "members:transfer_list", "bi-arrow-left-right"))
    if can_manage_baptisms(user) or can_view_members(user):
        member_items.append(_item("Baptism Register", "members:baptism_register", "bi-droplet"))

    sections = []
    if member_items:
        sections.append(_section("Directory", member_items, "people"))

    group_items = []
    if can_manage_departments(user) or can_view_members(user):
        group_items.append(_item("Departments", "members:department_list", "bi-diagram-2"))
    if can_manage_families(user) or can_view_members(user):
        group_items.append(_item("Families", "members:family_list", "bi-house-heart"))
    if can_manage_care_groups(user) or can_view_members(user):
        group_items.append(_item("Care groups", "members:care_group_list", "bi-people"))
    if can_manage_leadership(user) or can_view_members(user):
        group_items.append(_item("Leadership", "members:leadership_list", "bi-award"))
    if can_manage_spiritual_gifts(user) or can_view_members(user):
        group_items.append(_item("Spiritual Gifts", "members:spiritual_gift_list", "bi-stars"))
    if group_items:
        sections.append(_section("Households & ministries", group_items, "groups"))

    if can_view_meetings(user) or can_manage_meetings(user):
        meeting_items = [_item("Meetings", "meetings:list", "bi-calendar-event")]
        if can_manage_meetings(user):
            meeting_items.extend([
                _item("Schedule Meeting", "meetings:create", "bi-plus-circle"),
                _item("Attendance", "meetings:attendance_list", "bi-calendar-check"),
            ])
        if can_approve_minutes(user):
            meeting_items.append(_item("Pending Minutes", "meetings:pending_minutes", "bi-hourglass-split"))
        sections.append(_section("Meetings & attendance", meeting_items, "meetings"))

    if can_view_member_records(user):
        sections.append(_section("Membership records", [
            _item("Life Events", "members:record_list", "bi-journal-text"),
        ], "records"))

    return sections


def _reports_sections(user, active_church=None):
    sections = [
        _section("Report Center", [
            _item("Browse All Reports", "reports:index", "bi-grid"),
        ], "reports"),
    ]

    membership_reports = []
    finance_reports = []
    membership_more = []
    from reports.services import user_may_access_report

    def _report_item(key):
        meta = REPORT_CATALOG.get(key)
        if not meta or not user_may_access_report(user, key, active_church=active_church):
            return None
        return _item(meta["label"], icon=meta["icon"], report_key=key)

    featured_membership = set(NAV_REPORTS_FEATURED_MEMBERSHIP)

    for key in NAV_REPORTS_FEATURED_MEMBERSHIP:
        entry = _report_item(key)
        if entry:
            membership_reports.append(entry)
    for key in NAV_REPORTS_FEATURED_FINANCE:
        if len(finance_reports) >= NAV_REPORTS_FINANCE_NAV_MAX:
            break
        entry = _report_item(key)
        if entry:
            finance_reports.append(entry)

    for key, meta in sorted(REPORT_CATALOG.items(), key=lambda pair: pair[1].get("label", "")):
        if not user_may_access_report(user, key, active_church=active_church):
            continue
        if meta["permission"] != "members" and key in NAV_REPORTS_FEATURED_FINANCE:
            continue
        entry = _item(meta["label"], icon=meta["icon"], report_key=key)
        if meta["permission"] == "members" and key not in featured_membership:
            membership_more.append(entry)

    membership_reports.extend(membership_more)

    if membership_reports:
        sections.append(_section("Membership", membership_reports, "people"))

    if _can_access_financial_tools(user):
        if finance_reports:
            finance_reports.append(
                _item("All reports in Report Center", "reports:index", "bi-grid")
            )
            sections.append(_section("Financial", finance_reports, "analytics"))

        financial_tools = []
        if can_view_finance_reports(user):
            financial_tools.append(
                _item(
                    "Church Financial Overview",
                    "transactions:financial_dashboard",
                    "bi-file-earmark-bar-graph",
                )
            )
        # Budget vs Actual lives only in Report Center catalog (budget_vs_actual) —
        # do not duplicate a second destination to budgets:list.
        if can_view_audit_log(user):
            financial_tools.append(_item("Finance Audit Log", "transactions:audit_log", "bi-shield-check"))
        if financial_tools:
            sections.append(_section("Statements", financial_tools, "treasury"))

        giving_items = []
        if can_view_giving(user) or can_manage_giving(user):
            giving_items.append(_item("Member Giving", "giving:index", "bi-cash-stack"))
        if can_view_welfare(user) or can_manage_welfare_cases(user):
            giving_items.append(
                _item("Member Welfare Statement", "reports:welfare_statement", "bi-heart-pulse")
            )
        if giving_items:
            sections.append(_section("Giving", giving_items, "giving"))

    return sections


def get_main_navigation(user, active_church=None):
    if not user.is_authenticated:
        return []

    nav = []
    home_items = [_item("Overview", "dashboard:home", "bi-speedometer2")]
    home_items.append(_item("Notifications", "dashboard:notifications", "bi-bell"))
    if _can_access_work_inbox(user):
        home_items.append(_item("Work inbox", "dashboard:work_inbox", "bi-inbox"))
    if _can_view_remittance_desk(user):
        home_items.append(_item("Remittance desk", "dashboard:cutoff", "bi-calendar-check"))
    if len(home_items) == 1:
        nav.append(_link("home", "Home", "bi-house-door", "dashboard:home"))
    else:
        nav.append(_dropdown(
            "home", "Home", "bi-house-door",
            sections=[_section("Dashboard", home_items, "primary")],
        ))

    if _can_access_people(user):
        people_sections = _people_sections(user)
        if people_sections:
            people_url = "members:list" if (
                can_view_members(user) or can_manage_members(user)
            ) else ""
            nav.append(_dropdown(
                "people", "Members", "bi-people",
                sections=people_sections,
                url_name=people_url,
            ))

    if _can_access_finance(user):
        finance_sections = _finance_sections(user, active_church)
        if finance_sections:
            nav.append(_dropdown(
                "finance",
                "Finance",
                "bi-wallet2",
                sections=finance_sections,
                url_name=_finance_landing_url(user),
            ))

    if _can_access_reports(user):
        nav.append(_dropdown("reports", "Reports", "bi-bar-chart-line", sections=_reports_sections(user, active_church)))

    if _can_access_communications(user):
        comm_sections = []
        calendar_items = []
        if can_view_announcements(user):
            calendar_items.append(
                _item("Upcoming", "announcements:upcoming_calendar", "bi-calendar-heart")
            )
            if can_view_members(user) and getattr(user, "role", None) != UserRole.MEMBER:
                calendar_items.append(
                    _item("Birthday flyers", "announcements:birthday_desk", "bi-gift")
                )
        if can_approve_announcements(user):
            calendar_items.append(
                _item("Pending Announcements", "announcements:pending_approvals", "bi-hourglass-split")
            )
        if calendar_items:
            comm_sections.append(_section("Calendar", calendar_items, "calendar"))

        publishing_items = []
        if can_view_announcements(user) or can_archive_announcements(user):
            publishing_items.append(_item("All Announcements", "announcements:announcement_list", "bi-megaphone"))
        if can_create_announcements(user):
            publishing_items.append(_item("New Announcement", "announcements:create_announcement", "bi-pencil-square"))
        if publishing_items:
            comm_sections.append(_section("Announcements", publishing_items, "communications"))

        if can_create_announcements(user) or can_view_announcements(user):
            comm_sections.append(_section("My Work", [
                _item("My Submissions", "announcements:my_announcements", "bi-inbox"),
            ], "records"))

        history_items = []
        if can_view_church_history(user) or can_manage_church_history(user):
            history_items.append(
                _item("Church History", "organization:church_history_list", "bi-journal-richtext")
            )
        if can_manage_church_history(user):
            history_items.append(
                _item("Add History Entry", "organization:church_history_create", "bi-journal-plus")
            )
        if history_items:
            comm_sections.append(_section("Church History", history_items, "history"))

        if comm_sections:
            nav.append(_dropdown("communications", "Church Life", "bi-broadcast", sections=comm_sections))

    if can_view_all_churches(user):
        org_sections = [
            _section("Browse", [
                _item("Organization Tree", "organization:hierarchy", "bi-diagram-3"),
                _item("Units Directory", "organization:directory", "bi-list-ul"),
            ], "hierarchy"),
        ]
        if institution_onboarding_allowed() and can_onboard_churches(user):
            org_sections.append(_section("Onboarding", [
                _item("Onboard Church", "organization:church_onboard", "bi-building-add"),
                _item("Add Conference", "organization:conference_create", "bi-globe"),
            ], "onboarding"))
        if can_manage_organization(user):
            org_sections.append(_section("Add Structure", [
                _item("General Conference", "organization:general_conference_create", "bi-building"),
                _item("Union", "organization:union_create", "bi-globe2"),
                _item("Zone", "organization:zone_create", "bi-layers"),
                _item("District", "organization:district_create", "bi-pin-map"),
            ], "structure"))
        nav.append(_dropdown("organization", "Organization", "bi-diagram-3", sections=org_sections))

    settings_sections = []

    config_items = []
    if (
        can_manage_member_configuration(user)
        or can_manage_occupations(user)
        or can_manage_member_lookups(user)
        or can_manage_members(user)
    ):
        config_items.append(_item("Configuration", "members:configuration", "bi-sliders"))
    if can_manage_occupations(user) or can_manage_members(user):
        config_items.append(_item("Occupations", "members:occupation_list", "bi-briefcase"))
    if can_manage_member_lookups(user) or can_manage_members(user):
        config_items.append(_item("Member lists", "members:member_lookup_list", "bi-list-ul"))
    if config_items:
        settings_sections.append(_section("Configuration", config_items, "config"))

    ucc_items = []
    if can_manage_users(user):
        ucc_items.append(_item("Users & Access", "accounts:user_list", "bi-shield-lock"))
    elif can_manage_permissions(user):
        ucc_items.append(_item("Users & Access", "permissions:index", "bi-shield-lock"))
    if can_invite_users(user) and institution_invites_allowed():
        ucc_items.append(_item("Invite User", "accounts:invite_user", "bi-envelope-plus"))
    if can_view_activity_logs(user):
        ucc_items.append(_item("Activity Log", "accounts:activity_log", "bi-journal-text"))
    if can_manage_permissions(user):
        ucc_items.append(_item("Access overview", "permissions:index", "bi-shield-check"))
        ucc_items.append(_item("Role Matrix", "permissions:matrix", "bi-grid-3x3-gap"))
    if can_manage_overrides(user):
        ucc_items.append(_item("Permission Overrides", "permissions:override_list", "bi-sliders"))
    if can_view_permission_audit(user):
        ucc_items.append(_item("Permission Audit", "permissions:audit_log", "bi-journal-check"))
    if ucc_items:
        settings_sections.append(_section("Users & access", ucc_items, "users"))

    institution_items = []
    if can_manage_system_settings(user):
        institution_items.append(_item("System settings", "accounts:system_settings", "bi-sliders"))
    if can_manage_institution_branding(user):
        institution_items.append(_item("Institution branding", "accounts:institution_branding", "bi-palette"))
    if institution_items:
        settings_sections.append(_section("Institution", institution_items, "institution"))

    control_items = []
    if can_view_enterprise_controls(user):
        control_items.append(_item("Enterprise controls", "audit:controls_home", "bi-shield-check"))
    if can_view_risk_alerts(user):
        control_items.append(_item("Risk alerts", "intelligence:alert_list", "bi-exclamation-triangle"))
    if can_manage_risk_policy(user):
        control_items.append(_item("Risk policy", "intelligence:policy", "bi-sliders"))
    if can_view_approval_cases(user):
        control_items.append(_item("Approval cases", "approvals:case_list", "bi-diagram-3"))
    if can_manage_approval_policy(user):
        control_items.append(_item("Approval steps", "approvals:policy", "bi-list-ol"))
    if can_manage_approval_delegations(user):
        control_items.append(_item("Delegations", "approvals:delegations", "bi-person-check"))
    if control_items:
        settings_sections.append(_section("Controls", control_items, "controls"))

    if settings_sections:
        nav.append(_dropdown("settings", "Administration", "bi-gear-wide-connected", sections=settings_sections))

    return _prune_main_navigation(nav, user, active_church=active_church)


def get_account_navigation(user):
    if not user.is_authenticated:
        return []
    if getattr(user, "is_platform_user", False):
        return [
            _item("Platform Control", "sitecontrol:dashboard", "bi-sliders2"),
            _item("Logout", "dashboard:logout", "bi-box-arrow-right"),
        ]
    items = [
        _item("My Profile", "accounts:profile", "bi-person-circle"),
        _item("Notifications", "dashboard:notifications", "bi-bell"),
    ]
    if can_view_own_payslips(user):
        items.insert(1, _item("My Payslips", "payroll:my_payslips", "bi-receipt"))
    items.append(_item("Logout", "dashboard:logout", "bi-box-arrow-right"))
    return items


REPORT_RELATED_VIEWS = frozenset({
    "reports:index",
    "reports:run",
    "transactions:financial_dashboard",
    "transactions:budget_report",
    "transactions:audit_log",
    "giving:index",
})


def resolve_module_key(namespace, current_view=""):
    if current_view in REPORT_RELATED_VIEWS or namespace == "reports":
        return "reports"
    if current_view in (
        "organization:church_history_list",
        "organization:church_history_create",
        "organization:church_history_detail",
        "organization:church_history_edit",
    ):
        return "communications"
    if current_view in (
        "dashboard:cutoff",
        "dashboard:work_inbox",
        "members:configuration",
        "members:occupation_list",
        "members:occupation_add",
        "members:occupation_edit",
        "members:occupation_delete",
        "members:member_lookup_list",
        "members:member_lookup_add",
        "members:member_lookup_edit",
        "permissions:index",
        "permissions:audit_log",
    ):
        if current_view in ("dashboard:cutoff", "dashboard:work_inbox"):
            return "home"
        return "settings"
    if current_view == "dashboard:home":
        return "home"
    ns_map = {
        "members": "people",
        "meetings": "people",
        "transactions": "finance",
        "budgets": "finance",
        "ledger": "finance",
        "remittance": "finance",
        "payroll": "finance",
        "assets": "finance",
        "giving": "reports",
        "announcements": "communications",
        "organization": "organization",
        "accounts": "settings",
        "permissions": "settings",
        "portal": None,
        "dashboard": None,
    }
    return ns_map.get(namespace)


MODULE_TABS = {
    # Home dashboard links live in the main nav Home dropdown — no duplicate strip.
    "people": [
        _item("Directory", "members:list", "bi-list-ul"),
        _item("Visitors", "members:visitor_list", "bi-person-heart"),
        _item("Engagement", "members:engagement_review", "bi-person-exclamation"),
        _item("Care groups", "members:care_group_list", "bi-people"),
        _item("Meetings", "meetings:list", "bi-calendar-event"),
        _item("Transfers", "members:transfer_list", "bi-arrow-left-right"),
    ],
    "finance": [
        _item("Receipt", "transactions:record_receipt", "bi-plus-circle"),
        _item("Expense", "transactions:record_expense", "bi-dash-circle"),
        _item("Pending", "transactions:pending_approvals", "bi-hourglass-split"),
        _item("Transactions", "transactions:transaction_list", "bi-list-check"),
        _item("Journal", "ledger:entry", "bi-journal-plus"),
        _item("Adjustment", "transactions:adjustment_create", "bi-journal-richtext"),
        _item("Ledger", "ledger:index", "bi-journal-text"),
        _item("Budgets", "budgets:list", "bi-calculator"),
        _item("Remittance", "remittance:index", "bi-percent"),
        _item("Reconcile", "transactions:reconciliation_list", "bi-bank"),
        _item("Cash count", "transactions:cash_count_list", "bi-cash-stack"),
        _item("Payroll", "payroll:index", "bi-currency-exchange"),
        _item("Assets", "assets:index", "bi-box-seam"),
    ],
    "communications": [
        _item("Upcoming", "announcements:upcoming_calendar", "bi-calendar-heart"),
        _item("Birthday flyers", "announcements:birthday_desk", "bi-gift"),
        _item("Announcements", "announcements:announcement_list", "bi-megaphone"),
        _item("New", "announcements:create_announcement", "bi-pencil-square"),
        _item("My Posts", "announcements:my_announcements", "bi-inbox"),
        _item("History", "organization:church_history_list", "bi-journal-richtext"),
    ],
    "reports": [
        _item("Center", "reports:index", "bi-grid"),
        _item("Overview", "transactions:financial_dashboard", "bi-file-earmark-bar-graph"),
        _item("Giving", "giving:index", "bi-cash-stack"),
        _item("Audit", "transactions:audit_log", "bi-shield-check"),
    ],
    "organization": [
        _item("Hierarchy", "organization:hierarchy", "bi-diagram-3"),
        _item("Directory", "organization:directory", "bi-list-ul"),
        _item("Churches", "organization:directory", "bi-building", query="level=church"),
        _item("Onboard", "organization:church_onboard", "bi-building-add"),
    ],
    "settings": [
        _item("Configuration", "members:configuration", "bi-sliders"),
        _item("Occupations", "members:occupation_list", "bi-briefcase"),
        _item("Lists", "members:member_lookup_list", "bi-list-ul"),
        _item("Users", "accounts:user_list", "bi-shield-lock"),
        _item("Invite", "accounts:invite_user", "bi-envelope-plus"),
        _item("Activity", "accounts:activity_log", "bi-journal-text"),
        _item("Matrix", "permissions:matrix", "bi-grid-3x3-gap"),
        _item("Overrides", "permissions:override_list", "bi-sliders2"),
        _item("Perm Audit", "permissions:audit_log", "bi-journal-check"),
    ],
}

# Finance sticky tabs: single row in the UI (max five).
FINANCE_MODULE_TABS_MAX = 5

# Role-pruned finance tabs (url_name allow-lists). Admins / overseers keep full set.
FINANCE_TABS_TREASURY = frozenset({
    "transactions:record_receipt",
    "transactions:record_expense",
    "transactions:pending_approvals",
    "transactions:transaction_list",
    "ledger:entry",
    "transactions:adjustment_create",
    "ledger:index",
    "budgets:list",
    "remittance:index",
    "transactions:cash_count_list",
})
FINANCE_TABS_LEADERSHIP = frozenset({
    "transactions:record_receipt",
    "transactions:pending_approvals",
    "transactions:transaction_list",
    "remittance:index",
    "budgets:list",
    "transactions:cash_count_list",
})
FINANCE_TABS_SECRETARY = frozenset({
    "transactions:pending_approvals",
    "transactions:transaction_list",
    "budgets:list",
    "ledger:index",
})


def _prune_finance_tabs(user, tabs):
    """Keep finance module tabs role-relevant; permission filter already applied."""
    from accounts.models import UserRole

    if user.is_superuser or user.role in (
        UserRole.SUPER_ADMIN,
        UserRole.GENERAL_OVERSEER,
        UserRole.DISTRICT_PASTOR,
    ):
        priority = [
            "transactions:record_receipt",
            "transactions:record_expense",
            "transactions:pending_approvals",
            "transactions:transaction_list",
            "ledger:index",
            "ledger:entry",
            "budgets:list",
            "remittance:index",
            "transactions:adjustment_create",
            "transactions:reconciliation_list",
            "transactions:cash_count_list",
            "payroll:index",
            "assets:index",
        ]
        by_name = {t.get("url_name"): t for t in tabs}
        return [by_name[name] for name in priority if name in by_name][:FINANCE_MODULE_TABS_MAX]

    if user.role == UserRole.TREASURY:
        allow = FINANCE_TABS_TREASURY
        priority = [
            "transactions:record_receipt",
            "transactions:record_expense",
            "transactions:pending_approvals",
            "transactions:transaction_list",
            "ledger:entry",
            "ledger:index",
            "budgets:list",
            "remittance:index",
            "transactions:adjustment_create",
            "transactions:cash_count_list",
        ]
    elif user.role == UserRole.LOCAL_PASTOR:
        allow = FINANCE_TABS_LEADERSHIP
        priority = [
            "transactions:record_receipt",
            "transactions:pending_approvals",
            "transactions:transaction_list",
            "remittance:index",
            "budgets:list",
            "transactions:cash_count_list",
        ]
    elif user.role == UserRole.SECRETARY:
        allow = FINANCE_TABS_SECRETARY
        priority = [
            "transactions:pending_approvals",
            "transactions:transaction_list",
            "budgets:list",
            "ledger:index",
        ]
    else:
        allow = FINANCE_TABS_TREASURY | {
            "payroll:index",
            "assets:index",
            "transactions:reconciliation_list",
            "transactions:cash_count_list",
        }
        priority = [
            "transactions:record_receipt",
            "transactions:record_expense",
            "transactions:pending_approvals",
            "transactions:transaction_list",
            "ledger:entry",
            "transactions:adjustment_create",
            "remittance:index",
            "budgets:list",
            "transactions:reconciliation_list",
            "transactions:cash_count_list",
            "ledger:index",
            "payroll:index",
            "assets:index",
        ]

    by_name = {t.get("url_name"): t for t in tabs if t.get("url_name") in allow}
    return [by_name[name] for name in priority if name in by_name][:FINANCE_MODULE_TABS_MAX]


MODULE_LABELS = {
    "home": "Home",
    "people": "Members",
    "finance": "Finance",
    "communications": "Church Life",
    "reports": "Reports",
    "organization": "Organization",
    "settings": "Administration",
}


def get_page_eyebrow(module_key, module_tabs, current_view="", report_key=""):
    """Section › Page crumb for module chrome (skip bare Home overview)."""
    if not module_key:
        return None
    if module_key == "home" and current_view in ("", "dashboard:home"):
        return None
    section = MODULE_LABELS.get(module_key, module_key.replace("_", " ").title())
    if module_key == "home" and current_view == "dashboard:cutoff":
        return {"section": "Dashboard", "page": "Remittance desk"}
    if module_key == "home" and current_view == "dashboard:work_inbox":
        return {"section": "Dashboard", "page": "Work inbox"}
    if module_key == "reports" and current_view == "reports:index":
        return {"section": section, "page": "Report Center"}
    page = None
    for tab in module_tabs or []:
        if tab.get("report_key") and report_key and tab["report_key"] == report_key:
            page = tab["label"]
            break
        if not tab.get("report_key") and tab.get("url_name") == current_view:
            page = tab["label"]
            break
    if report_key and not page:
        from reports.registry import REPORT_CATALOG

        meta = REPORT_CATALOG.get(report_key)
        if meta:
            page = meta.get("label")
    return {"section": section, "page": page}


def _prune_main_navigation(nav, user, active_church=None):
    """Drop menu items the user cannot open; hide empty dropdowns."""
    pruned = []
    for menu in nav:
        if menu.get("type") == "dropdown":
            sections = menu.get("sections") or []
            new_sections = []
            for section in sections:
                items = [
                    item
                    for item in section.get("items") or []
                    if _tab_allowed(user, item.get("url_name", ""), active_church, item)
                ]
                if items:
                    new_sections.append({**section, "items": items})
            if not new_sections:
                continue
            menu = {**menu, "sections": new_sections}
        pruned.append(menu)
    return pruned


def annotate_nav_badges(nav, badges):
    if not badges:
        return nav
    for menu in nav:
        count = badges.get(menu.get("id"))
        if count:
            menu["badge"] = count
    return nav


def _tab_allowed(user, url_name, active_church=None, item=None):
    """Return True if the module tab or nav item URL is allowed for this user."""
    if item and item.get("report_key"):
        from reports.services import user_may_access_report

        return user_may_access_report(
            user, item["report_key"], active_church=active_church
        )
    checkers = {
        "dashboard:home": lambda: True,
        "dashboard:notifications": lambda: True,
        "dashboard:work_inbox": lambda: _can_access_work_inbox(user),
        "dashboard:cutoff": lambda: _can_view_remittance_desk(user),
        "members:configuration": lambda: (
            can_manage_member_configuration(user)
            or can_manage_occupations(user)
            or can_manage_member_lookups(user)
            or can_manage_members(user)
        ),
        "members:occupation_list": lambda: can_manage_occupations(user) or can_manage_members(user),
        "members:member_lookup_list": lambda: can_manage_member_lookups(user) or can_manage_members(user),
        "members:list": lambda: can_view_members(user) or can_manage_members(user),
        "members:add": lambda: can_add_members(user),
        "members:visitor_list": lambda: can_view_members(user) or can_manage_members(user),
        "members:engagement_review": lambda: can_view_members(user) or can_manage_members(user),
        "members:department_list": lambda: can_manage_departments(user) or can_view_members(user),
        "members:family_list": lambda: can_manage_families(user) or can_view_members(user),
        "members:care_group_list": lambda: can_manage_care_groups(user) or can_view_members(user),
        "members:care_group_desk": lambda: can_manage_care_groups(user) or can_view_members(user),
        "members:care_group_sheet": lambda: can_manage_care_groups(user) or can_view_members(user),
        "members:leadership_list": lambda: can_manage_leadership(user) or can_view_members(user),
        "members:spiritual_gift_list": lambda: can_manage_spiritual_gifts(user) or can_view_members(user),
        "members:baptism_register": lambda: can_manage_baptisms(user) or can_view_members(user),
        "meetings:list": lambda: can_view_meetings(user) or can_manage_meetings(user),
        "members:transfer_list": lambda: can_transfer_members(user),
        "members:record_list": lambda: can_view_member_records(user),
        "ledger:index": lambda: can_view_ledger(user) and _church_feature(active_church, "ledger", user),
        "ledger:accounts": lambda: can_view_ledger(user) and _church_feature(active_church, "ledger", user),
        "ledger:categories": lambda: (
            can_manage_gl_categories(user) or can_view_ledger(user)
        ) and _church_feature(active_church, "ledger", user),
        "ledger:entry": lambda: can_manage_ledger_entries(user) and _church_feature(active_church, "ledger", user),
        "transactions:adjustment_create": lambda: (
            can_create_adjustment_journals(user) and _church_feature(active_church, "ledger", user)
        ),
        "transactions:record_receipt": lambda: can_manage_receipts(user),
        "transactions:record_expense": lambda: can_manage_expenses(user),
        "transactions:record_remittance": lambda: can_manage_finances(user)
        and _church_feature(active_church, "remittance", user),
        "transactions:transaction_list": lambda: can_view_transactions(user),
        "transactions:pending_approvals": lambda: can_view_pending_approvals(user),
        "budgets:list": lambda: can_view_budgets(user) or can_manage_budgets(user),
        "transactions:reconciliation_list": lambda: (
            can_view_reconciliation(user) or can_manage_reconciliation(user)
        ),
        "transactions:cash_count_list": lambda: (
            can_view_cash_counts(user) or can_record_cash_counts(user)
        ),
        "remittance:index": lambda: _can_access_remittance_policy_index(user)
        and _church_feature(active_church, "remittance", user),
        "remittance:settlements": lambda: _can_view_settlement_desk(user),
        "remittance:welfare": lambda: _can_access_remittance_policy_index(user)
        and _church_feature(active_church, "remittance", user),
        "ledger:entries": lambda: can_manage_ledger_entries(user)
        and _church_feature(active_church, "ledger", user),
        "ledger:category_report": lambda: can_view_ledger(user)
        and _church_feature(active_church, "ledger", user),
        "meetings:create": lambda: can_manage_meetings(user),
        "meetings:attendance_list": lambda: can_manage_meetings(user),
        "meetings:pending_minutes": lambda: can_approve_minutes(user),
        "contributions:campaign_list": lambda: _church_feature(
            active_church, "contribution_campaigns", user
        )
        and (
            can_view_contribution_reports(user)
            or can_manage_contribution_campaigns(user)
            or can_record_contributions(user)
            or can_manage_finances(user)
        ),
        "contributions:campaign_create": lambda: _church_feature(
            active_church, "contribution_campaigns", user
        )
        and (can_manage_contribution_campaigns(user) or can_manage_finances(user)),
        "reports:welfare_statement": lambda: (
            can_view_welfare(user) or can_manage_welfare_cases(user)
        )
        and _church_feature(active_church, "remittance", user),
        "assets:asset_list": lambda: (
            can_view_assets(user) or can_manage_assets(user) or can_manage_asset_policy(user)
        )
        and _church_feature(active_church, "assets", user),
        "assets:asset_create": lambda: can_manage_assets(user)
        and _church_feature(active_church, "assets", user),
        "assets:activity_log": lambda: can_manage_assets(user)
        and _church_feature(active_church, "assets", user),
        "assets:category_list": lambda: can_manage_asset_policy(user)
        and _church_feature(active_church, "assets", user),
        "assets:run_depreciation": lambda: can_manage_asset_policy(user)
        and _church_feature(active_church, "assets", user),
        "assets:policy_edit": lambda: can_manage_asset_policy(user)
        and _church_feature(active_church, "assets", user),
        "assets:hierarchy": lambda: can_view_all_churches(user)
        and _church_feature(active_church, "assets", user),
        "payroll:employee_list": lambda: can_manage_payroll(user)
        and _church_feature(active_church, "payroll", user),
        "payroll:run_list": lambda: can_manage_payroll(user)
        and _church_feature(active_church, "payroll", user),
        "payroll:hierarchy": lambda: can_manage_payroll(user)
        and _church_feature(active_church, "payroll", user),
        "payroll:policy_index": lambda: can_manage_payroll_policy(user)
        and _church_feature(active_church, "payroll", user),
        "organization:conference_create": lambda: can_manage_organization(user)
        and institution_onboarding_allowed(),
        "organization:general_conference_create": lambda: can_manage_organization(user),
        "organization:union_create": lambda: can_manage_organization(user),
        "organization:zone_create": lambda: can_manage_organization(user),
        "organization:district_create": lambda: can_manage_organization(user),
        "accounts:system_settings": lambda: can_manage_system_settings(user),
        "accounts:institution_branding": lambda: can_manage_institution_branding(user),
        "permissions:index": lambda: can_manage_permissions(user) or can_manage_users(user),
        "payroll:index": lambda: (
            (can_view_payroll(user) or can_manage_payroll(user))
            and _church_feature(active_church, "payroll", user)
        ),
        "assets:index": lambda: (
            (can_view_assets(user) or can_manage_assets(user) or can_manage_asset_policy(user))
            and _church_feature(active_church, "assets", user)
        ),
        "announcements:upcoming_calendar": lambda: can_view_announcements(user),
        "announcements:birthday_desk": lambda: (
            can_view_announcements(user)
            and can_view_members(user)
            and getattr(user, "role", None) != UserRole.MEMBER
        ),
        "announcements:announcement_list": lambda: (
            can_view_announcements(user) or can_archive_announcements(user)
        ),
        "announcements:create_announcement": lambda: can_create_announcements(user),
        "announcements:my_announcements": lambda: (
            can_view_announcements(user) or can_create_announcements(user)
        ),
        "announcements:pending_approvals": lambda: can_approve_announcements(user),
        "organization:church_history_list": lambda: (
            can_view_church_history(user) or can_manage_church_history(user)
        ),
        "organization:church_history_create": lambda: can_manage_church_history(user),
        "reports:index": lambda: _can_access_reports(user),
        "transactions:financial_dashboard": lambda: can_view_finance_reports(user),
        "giving:index": lambda: can_view_giving(user) or can_manage_giving(user),
        "transactions:audit_log": lambda: can_view_audit_log(user),
        "audit:controls_home": lambda: can_view_enterprise_controls(user),
        "audit:event_list": lambda: can_view_enterprise_audit(user),
        "intelligence:alert_list": lambda: can_view_risk_alerts(user),
        "intelligence:policy": lambda: can_manage_risk_policy(user),
        "approvals:case_list": lambda: can_view_approval_cases(user),
        "approvals:policy": lambda: can_manage_approval_policy(user),
        "approvals:delegations": lambda: can_manage_approval_delegations(user),
        "organization:hierarchy": lambda: can_view_all_churches(user),
        "organization:directory": lambda: can_view_all_churches(user),
        "organization:church_onboard": lambda: (
            can_onboard_churches(user) and institution_onboarding_allowed()
        ),
        "accounts:user_list": lambda: can_manage_users(user),
        "accounts:invite_user": lambda: can_invite_users(user) and institution_invites_allowed(),
        "accounts:activity_log": lambda: can_view_activity_logs(user),
        "transactions:period_list": lambda: can_manage_working_day(user),
        "permissions:index": lambda: can_manage_permissions(user),
        "permissions:matrix": lambda: can_manage_permissions(user),
        "permissions:override_list": lambda: can_manage_permissions(user),
        "permissions:audit_log": lambda: can_manage_permissions(user),
    }
    check = checkers.get(url_name)
    if check is None:
        return False
    return check()


def get_module_tabs(user, namespace, current_view="", active_church=None):
    if not user.is_authenticated:
        return None, None

    module_key = resolve_module_key(namespace, current_view)
    if not module_key:
        return None, None

    tabs = [
        t for t in MODULE_TABS.get(module_key, [])
        if _tab_allowed(user, t.get("url_name", ""), active_church)
    ]

    if module_key == "people" and not _can_access_people(user):
        return None, None

    if module_key == "finance" and not _can_access_finance(user):
        return None, None
    if module_key == "finance" and not _church_feature(active_church, "budgets", user):
        tabs = [t for t in tabs if t.get("url_name") != "budgets:list"]
    if module_key == "finance":
        tabs = _prune_finance_tabs(user, tabs)

    if module_key == "reports" and not _can_access_reports(user):
        return None, None

    if module_key == "communications":
        if not _can_access_communications(user):
            return None, None
        if can_approve_announcements(user):
            pending = _item("Pending", "announcements:pending_approvals", "bi-hourglass-split")
            if _tab_allowed(user, pending["url_name"], active_church):
                tabs.append(pending)

    if module_key == "organization" and not can_view_all_churches(user):
        return None, None

    if module_key == "settings" and not (
        can_manage_users(user)
        or can_invite_users(user)
        or can_view_activity_logs(user)
        or can_manage_permissions(user)
        or can_manage_overrides(user)
        or can_view_permission_audit(user)
        or can_manage_working_day(user)
        or can_manage_member_configuration(user)
        or can_manage_occupations(user)
        or can_manage_member_lookups(user)
        or can_manage_members(user)
    ):
        return None, None

    # Report catalog lives in Report Center — do not inflate sticky tabs.

    if not tabs and module_key != "reports":
        return None, None

    return module_key, tabs


def nav_item_is_active(item, current_view, report_key=""):
    if item.get("report_key"):
        return current_view == "reports:run" and item["report_key"] == report_key
    return current_view == item.get("url_name")
