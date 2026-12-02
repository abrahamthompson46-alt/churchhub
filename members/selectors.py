"""
Read/query helpers for the members domain.

Views and services call selectors for church-scoped querysets.
Business rules stay in services; persistence writes stay in repositories.
"""

from __future__ import annotations

from django.db.models import Count, Exists, OuterRef, Q, Value
from django.db.models.functions import Concat
from django.shortcuts import get_object_or_404
from django.utils import timezone

from church_system.church_scope import filter_by_church
from organization.models import Church, Conference, District
from permissions.scoping import get_manageable_churches

from .models import (
    CareGroup,
    CareGroupMembership,
    CarePartnership,
    Department,
    Family,
    LeadershipRole,
    Member,
    MemberLocation,
    MemberSpiritualGift,
    MemberTransfer,
    Occupation,
    Record,
    RecordType,
    SpiritualGift,
    TransferStatus,
    Visitor,
)


def _years_ago(today, years):
    try:
        return today.replace(year=today.year - years)
    except ValueError:
        return today.replace(year=today.year - years, day=28)


def age_group_q_map(today=None):
    """SQL Q objects for AGE_GROUP_CHOICES (Child 0–12 … Senior 60+)."""
    today = today or timezone.localdate()
    return {
        "CHILD": Q(date_of_birth__isnull=False, date_of_birth__gt=_years_ago(today, 13)),
        "TEEN": Q(
            date_of_birth__isnull=False,
            date_of_birth__lte=_years_ago(today, 13),
            date_of_birth__gt=_years_ago(today, 18),
        ),
        "YOUTH": Q(
            date_of_birth__isnull=False,
            date_of_birth__lte=_years_ago(today, 18),
            date_of_birth__gt=_years_ago(today, 36),
        ),
        "ADULT": Q(
            date_of_birth__isnull=False,
            date_of_birth__lte=_years_ago(today, 36),
            date_of_birth__gt=_years_ago(today, 60),
        ),
        "SENIOR": Q(date_of_birth__isnull=False, date_of_birth__lte=_years_ago(today, 60)),
    }


def apply_age_group_filter(qs, age_group):
    """Filter by age-group using DOB date bounds (SQL), matching age_group_for_age()."""
    if not age_group:
        return qs
    q_map = age_group_q_map()
    q = q_map.get(age_group)
    if q is None:
        return qs
    return qs.filter(q)


# ---------------------------------------------------------------------------
# Member directory / detail
# ---------------------------------------------------------------------------


def members_hidden_outside_active_church_count(request, active_church):
    """Members elsewhere in scope when a single church is selected (UI hint)."""
    if not active_church:
        return 0
    from permissions.checks import can_view_all_churches

    if not can_view_all_churches(request.user):
        return 0
    church_ids = list(
        get_manageable_churches(request.user).values_list("pk", flat=True)
    )
    if not church_ids:
        return 0
    return (
        Member.objects.filter(church_id__in=church_ids)
        .exclude(church_id=active_church.pk)
        .count()
    )


def members_directory_base_qs(request):
    return filter_by_church(
        Member.objects.select_related("church", "occupation", "department", "family"),
        request,
    )


def members_base_qs(request):
    return filter_by_church(Member.objects.all(), request)


def member_directory_qs(
    request,
    *,
    q="",
    status="",
    department="",
    gender="",
    age_group="",
    care_status="",
    occupation="",
):
    qs = members_directory_base_qs(request)
    if q:
        from church_system.phone import normalize_phone_storage

        phone_q = normalize_phone_storage(q)
        name_filters = (
            Q(first_name__icontains=q)
            | Q(last_name__icontains=q)
            | Q(membership_number__icontains=q)
            | Q(occupation__name__icontains=q)
        )
        if phone_q and len(phone_q) >= 3:
            qs = qs.filter(name_filters | Q(phone__icontains=phone_q))
        else:
            qs = qs.filter(name_filters | Q(phone__icontains=q))
    if status:
        qs = qs.filter(membership_status=status)
    if department:
        qs = qs.filter(department_id=department)
    if gender:
        qs = qs.filter(gender=gender)
    if age_group:
        qs = apply_age_group_filter(qs, age_group)
    if care_status == "ungrouped":
        qs = qs.filter(
            ~Exists(
                CareGroupMembership.objects.filter(
                    member_id=OuterRef("pk"), left_at__isnull=True
                )
            )
        )
    elif care_status == "unpaired":
        qs = qs.filter(
            Exists(
                CareGroupMembership.objects.filter(
                    member_id=OuterRef("pk"), left_at__isnull=True
                )
            )
        ).exclude(
            Exists(
                CarePartnership.objects.filter(
                    is_active=True,
                    group__church_id=OuterRef("church_id"),
                ).filter(
                    Q(member_a_id=OuterRef("pk")) | Q(member_b_id=OuterRef("pk"))
                )
            )
        )
    if occupation == "missing":
        qs = qs.filter(occupation__isnull=True)
    return qs.order_by("last_name", "first_name")


def member_for_request(request, member_id, *, detail=False, with_church=False):
    qs = Member.objects.all()
    if detail:
        qs = qs.select_related("church", "occupation", "department", "family")
    elif with_church:
        qs = qs.select_related("church")
    return get_object_or_404(filter_by_church(qs, request), id=member_id)


def member_pk_for_request(request, pk):
    return get_object_or_404(filter_by_church(Member.objects.all(), request), pk=pk)


def active_members_search_qs(request):
    return filter_by_church(
        Member.objects.filter(is_active=True).select_related(
            "department", "church", "family", "occupation"
        ),
        request,
    )


def member_search_results_qs(request, *, member_id="", q=""):
    qs = active_members_search_qs(request)
    if member_id:
        return qs.filter(pk=member_id).order_by("last_name", "first_name")[:20]
    if not q:
        return qs.none()
    qs = qs.annotate(
        search_name=Concat("first_name", Value(" "), "last_name"),
    ).filter(
        Q(first_name__icontains=q)
        | Q(last_name__icontains=q)
        | Q(phone__icontains=q)
        | Q(membership_number__icontains=q)
        | Q(search_name__icontains=q)
        | Q(address__icontains=q)
        | Q(membership_status__icontains=q)
        | Q(gender__icontains=q)
        | Q(department__name__icontains=q)
        | Q(family__name__icontains=q)
        | Q(occupation__name__icontains=q)
    )
    return qs.order_by("last_name", "first_name")[:20]


def member_recent_records(member, limit=10):
    return member.records.order_by("-event_date")[:limit]


def member_recent_transfers(member, limit=5):
    return member.transfers.select_related("from_church", "to_church").order_by(
        "-created_at"
    )[:limit]


def member_gift_assignments(member):
    return member.spiritual_gift_assignments.select_related("gift")


def member_active_leadership_roles(member):
    return member.leadership_roles.filter(is_active=True).select_related("department")


def member_attendance_present_count(member):
    try:
        from meetings.models import MeetingAttendance

        return MeetingAttendance.objects.filter(member=member, is_present=True).count()
    except Exception:
        return 0


def members_with_phone(church, phone, *, exclude_pk=None):
    from church_system.phone import normalize_phone_storage

    phone = normalize_phone_storage(phone)
    qs = Member.objects.filter(church=church, phone=phone)
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    return qs


def members_with_membership_number(church, membership_number, *, exclude_pk=None):
    qs = Member.objects.filter(church=church, membership_number=membership_number)
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    return qs


def members_name_match(church, first_name, last_name, *, exclude_pk=None):
    qs = Member.objects.filter(
        church=church,
        first_name__iexact=(first_name or "").strip(),
        last_name__iexact=(last_name or "").strip(),
    )
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    return qs


def members_assigned_to_department(department):
    return Member.objects.filter(department=department)


def completed_transfers_from_church_count(church):
    return MemberTransfer.objects.filter(
        from_church=church,
        status=TransferStatus.COMPLETED,
    ).count()


# ---------------------------------------------------------------------------
# Records / baptism
# ---------------------------------------------------------------------------


def records_qs(
    request,
    *,
    record_type="",
    status="",
    q="",
    date_from=None,
    date_to=None,
):
    qs = filter_by_church(
        Record.objects.select_related("member", "church").order_by("-event_date"),
        request,
    )
    if record_type:
        qs = qs.filter(record_type=record_type)
    if status:
        qs = qs.filter(status=status)
    if q:
        qs = qs.filter(
            Q(member__first_name__icontains=q)
            | Q(member__last_name__icontains=q)
            | Q(title__icontains=q)
            | Q(place__icontains=q)
            | Q(description__icontains=q)
            | Q(certificate_number__icontains=q)
        )
    if date_from:
        qs = qs.filter(event_date__gte=date_from)
    if date_to:
        qs = qs.filter(event_date__lte=date_to)
    return qs


def record_for_request(request, pk, *, with_member=False):
    qs = Record.objects.all()
    if with_member:
        qs = qs.select_related("member")
    return get_object_or_404(filter_by_church(qs, request), pk=pk)


def baptism_records_qs(request, *, q="", date_from=None, date_to=None, status=""):
    qs = filter_by_church(
        Record.objects.filter(record_type=RecordType.BAPTISM).select_related(
            "member", "church"
        ),
        request,
    )
    if q:
        qs = qs.filter(
            Q(member__first_name__icontains=q)
            | Q(member__last_name__icontains=q)
            | Q(title__icontains=q)
            | Q(place__icontains=q)
            | Q(certificate_number__icontains=q)
            | Q(officiant__icontains=q)
        )
    if date_from:
        qs = qs.filter(event_date__gte=date_from)
    if date_to:
        qs = qs.filter(event_date__lte=date_to)
    if status:
        qs = qs.filter(status=status)
    return qs.order_by("-event_date")


# ---------------------------------------------------------------------------
# Departments / families
# ---------------------------------------------------------------------------


def departments_qs(request):
    return filter_by_church(
        Department.objects.annotate(members_total=Count("members")).order_by("name"),
        request,
    )


def department_for_request(request, pk):
    return get_object_or_404(filter_by_church(Department.objects.all(), request), pk=pk)


def occupations_qs(request):
    return filter_by_church(Occupation.objects.all().order_by("name"), request)


def occupation_for_request(request, pk):
    return get_object_or_404(filter_by_church(Occupation.objects.all(), request), pk=pk)


def families_qs(request):
    return filter_by_church(
        Family.objects.select_related("head")
        .annotate(members_total=Count("members"))
        .order_by("name"),
        request,
    )


def family_for_request(request, pk):
    return get_object_or_404(
        filter_by_church(Family.objects.select_related("head"), request),
        pk=pk,
    )


def family_members(family):
    return family.members.order_by("last_name", "first_name")


def member_locations_qs(request):
    return filter_by_church(MemberLocation.objects.all().order_by("name"), request)


def member_location_for_request(request, pk):
    return get_object_or_404(filter_by_church(MemberLocation.objects.all(), request), pk=pk)


def care_groups_qs(request):
    return filter_by_church(
        CareGroup.objects.select_related("location", "leader")
        .annotate(
            members_total=Count(
                "memberships",
                filter=Q(memberships__left_at__isnull=True),
                distinct=True,
            ),
            pairs_total=Count(
                "partnerships",
                filter=Q(partnerships__is_active=True),
                distinct=True,
            ),
            waiting_total=Count(
                "memberships",
                filter=Q(
                    memberships__left_at__isnull=True,
                    memberships__awaiting_partner=True,
                ),
                distinct=True,
            ),
        )
        .order_by("location__name", "name"),
        request,
    )


def care_group_for_request(request, pk):
    return get_object_or_404(
        filter_by_church(CareGroup.objects.select_related("location", "leader"), request),
        pk=pk,
    )


def care_group_roster(group):
    return (
        CareGroupMembership.objects.filter(group=group, left_at__isnull=True)
        .select_related("member")
        .order_by("member__last_name", "member__first_name")
    )


def care_group_partnerships(group):
    return (
        CarePartnership.objects.filter(group=group, is_active=True)
        .select_related("member_a", "member_b")
        .order_by("member_a__last_name", "member_a__first_name")
    )


def members_available_for_care_group(church, group=None):
    """Church members not already in an active care group."""
    taken_ids = CareGroupMembership.objects.filter(left_at__isnull=True).values("member_id")
    return (
        Member.objects.filter(church=church, is_deleted=False)
        .exclude(pk__in=taken_ids)
        .order_by("last_name", "first_name")
    )


def care_partnership_for_request(request, group, partnership_id):
    return get_object_or_404(
        CarePartnership.objects.filter(group=group, is_active=True).select_related(
            "member_a", "member_b", "group"
        ),
        pk=partnership_id,
    )


def unpaired_members_in_group(group):
    paired_ids = set()
    for pair in care_group_partnerships(group):
        paired_ids.add(pair.member_a_id)
        paired_ids.add(pair.member_b_id)
    return [
        row.member
        for row in care_group_roster(group)
        if row.member_id not in paired_ids
    ]


def members_suggested_for_care_group(group, limit=8):
    """Members likely to belong here: address matches location, then ungrouped people."""
    loc = (group.location.name or "").strip()
    in_this = CareGroupMembership.objects.filter(group=group, left_at__isnull=True).values("member_id")
    base = Member.objects.filter(church=group.church, is_active=True).exclude(pk__in=in_this)
    ungrouped = ~Exists(
        CareGroupMembership.objects.filter(member_id=OuterRef("pk"), left_at__isnull=True)
    )
    suggested = []
    if len(loc) >= 3:
        suggested = list(base.filter(address__icontains=loc).order_by("last_name", "first_name")[:limit])
    if len(suggested) < limit:
        seen = {m.pk for m in suggested}
        extra = list(
            base.filter(ungrouped)
            .exclude(pk__in=seen)
            .order_by("last_name", "first_name")[: limit - len(suggested)]
        )
        suggested.extend(extra)
    return suggested


def care_group_desk(request):
    """Ungrouped members and grouped members who still need a partner."""
    groups = care_groups_qs(request)
    members = filter_by_church(Member.objects.filter(is_active=True), request)
    active_ids = CareGroupMembership.objects.filter(
        left_at__isnull=True, group__in=groups
    ).values("member_id")
    ungrouped = members.exclude(pk__in=active_ids).order_by("last_name", "first_name")
    paired_ids = CarePartnership.objects.filter(is_active=True, group__in=groups).values_list(
        "member_a_id", "member_b_id"
    )
    paired = set()
    for a, b in paired_ids:
        paired.add(a)
        paired.add(b)
    unpaired = (
        CareGroupMembership.objects.filter(left_at__isnull=True, group__in=groups)
        .select_related("member", "group", "group__location")
        .exclude(member_id__in=paired)
        .order_by("group__location__name", "group__name", "member__last_name")
    )
    partner_choices = {}
    for row in unpaired:
        partner_choices.setdefault(row.group_id, []).append(row.member)
    return {
        "ungrouped": ungrouped,
        "unpaired": unpaired,
        "groups": list(groups),
        "partner_choices": partner_choices,
    }


def member_care_context(member):
    membership = (
        CareGroupMembership.objects.filter(member=member, left_at__isnull=True)
        .select_related("group", "group__location")
        .first()
    )
    if not membership:
        return {"membership": None, "partner": None}
    pair = (
        CarePartnership.objects.filter(is_active=True, group=membership.group)
        .filter(Q(member_a=member) | Q(member_b=member))
        .select_related("member_a", "member_b")
        .first()
    )
    partner = pair.other_member(member) if pair else None
    return {"membership": membership, "partner": partner}


# ---------------------------------------------------------------------------
# Transfers
# ---------------------------------------------------------------------------


def transfer_destination_churches(from_church):
    """Receiving churches for a transfer request (denomination wall, not org scope).

    Same denomination may include other conferences and districts. If the
    sending church has no denomination, destinations stay inside its conference.
    """
    dest = (
        Church.objects.filter(is_active=True)
        .exclude(pk=from_church.pk)
        .select_related("district__zone__conference")
    )
    denom = from_church.denomination
    if denom:
        return dest.filter(district__zone__conference__denomination=denom)
    if from_church.district_id:
        return dest.filter(
            district__zone__conference_id=from_church.district.zone.conference_id
        )
    return dest.none()


def transfer_destination_conferences(from_church):
    dest = transfer_destination_churches(from_church)
    return (
        Conference.objects.filter(zones__districts__churches__in=dest)
        .distinct()
        .order_by("name")
    )


def transfer_destination_districts(from_church, conference):
    if conference is None:
        return District.objects.none()
    dest = transfer_destination_churches(from_church)
    return (
        District.objects.filter(zone__conference=conference, churches__in=dest)
        .select_related("zone")
        .distinct()
        .order_by("name")
    )


def transfer_destination_churches_in_district(from_church, district):
    if district is None:
        return Church.objects.none()
    return transfer_destination_churches(from_church).filter(district=district).order_by(
        "name"
    )


def transfers_for_user_qs(user, *, status="", direction="", church=None):
    allowed_churches = get_manageable_churches(user)
    qs = (
        MemberTransfer.objects.select_related(
            "member",
            "from_church",
            "to_church",
            "requested_by",
            "from_church__district__zone__conference",
            "to_church__district__zone__conference",
        )
        .filter(Q(from_church__in=allowed_churches) | Q(to_church__in=allowed_churches))
        .order_by("-created_at")
    )
    if status:
        qs = qs.filter(status=status)
    if church is not None:
        if direction == "in":
            qs = qs.filter(to_church=church)
        elif direction == "out":
            qs = qs.filter(from_church=church)
    elif direction == "in":
        qs = qs.filter(to_church__in=allowed_churches)
    elif direction == "out":
        qs = qs.filter(from_church__in=allowed_churches)
    return qs


def transfer_for_user(user, pk):
    return get_object_or_404(
        MemberTransfer.objects.select_related(
            "member",
            "from_church__district__zone__conference",
            "to_church__district__zone__conference",
            "requested_by",
            "processed_by",
        ),
        pk=pk,
    )


def pending_transfer_exists(member):
    return MemberTransfer.objects.filter(
        member=member,
        status=TransferStatus.PENDING,
    ).exists()


# ---------------------------------------------------------------------------
# Leadership / gifts
# ---------------------------------------------------------------------------


def leadership_roles_qs(request):
    return filter_by_church(
        LeadershipRole.objects.select_related("member", "department", "church"),
        request,
    ).order_by("-is_active", "title")


def leadership_role_for_request(request, pk):
    return get_object_or_404(
        filter_by_church(
            LeadershipRole.objects.select_related("member"),
            request,
        ),
        pk=pk,
    )


def active_leadership_roles_for_member_church(member, church):
    return LeadershipRole.objects.filter(
        member=member,
        church=church,
        is_active=True,
    )


def spiritual_gifts_qs(request):
    return filter_by_church(
        SpiritualGift.objects.annotate(
            members_total=Count("member_assignments", distinct=True)
        ),
        request,
    )


def gift_assignment_for_member(member, assignment_id):
    return get_object_or_404(
        MemberSpiritualGift.objects.select_related("gift"),
        pk=assignment_id,
        member=member,
    )


def active_leadership_roles_for_department(department):
    return LeadershipRole.objects.filter(department=department, is_active=True)


# ---------------------------------------------------------------------------
# Visitors
# ---------------------------------------------------------------------------


def visitors_qs(request, *, q="", status="", date_from=None, date_to=None):
    qs = filter_by_church(
        Visitor.objects.select_related(
            "church", "invited_by", "assigned_elder", "converted_member"
        ),
        request,
    )
    if q:
        qs = qs.filter(
            Q(first_name__icontains=q)
            | Q(last_name__icontains=q)
            | Q(phone__icontains=q)
            | Q(email__icontains=q)
        )
    if status:
        qs = qs.filter(follow_up_status=status)
    if date_from:
        qs = qs.filter(visit_date__gte=date_from)
    if date_to:
        qs = qs.filter(visit_date__lte=date_to)
    return qs.order_by("-visit_date", "-created_at")


def visitor_for_request(request, pk):
    return get_object_or_404(
        filter_by_church(
            Visitor.objects.select_related(
                "church", "invited_by", "assigned_elder", "converted_member"
            ),
            request,
        ),
        pk=pk,
    )
