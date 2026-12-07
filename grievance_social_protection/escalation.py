"""Escalation: a grievance not resolved in time moves up from the district to the region, then to TASAF HQ.

- Level 0 is the district (not escalated), 1 the region, 2 TASAF HQ (the last level).
- The daily job (``tasks.escalate_overdue_grievances``) escalates a grievance that is still Received, Open
  or In progress: past its deadline it goes to the region; ``escalation_days_at_region`` days after that,
  to HQ. It also warns the handler ``escalation_warning_days`` before the deadline.
- Staff with the escalate right (127012) can escalate one by hand earlier, with a reason.
- The status does not change: the grievance stays In progress (or Received/Open) and is resolved and closed
  as usual. Each escalation is recorded in ``json_ext["escalations"]``.
- The owners of a level are the users holding that level's right (127013 region, 127014 HQ) whose
  locations cover the grievance's place. They are notified (notifications module, grievance adapter).
"""
from datetime import timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.utils import timezone

from grievance_social_protection.apps import TicketConfig
from grievance_social_protection.models import Ticket

DISTRICT, REGION, HQ = 0, 1, 2
LEVEL_NAMES = {DISTRICT: "District", REGION: "Region", HQ: "TASAF HQ"}
ESCALATABLE_STATUSES = (
    Ticket.TicketStatus.RECEIVED,
    Ticket.TicketStatus.OPEN,
    Ticket.TicketStatus.IN_PROGRESS,
)


def level_name(level):
    return LEVEL_NAMES.get(int(level or 0), str(level))


TIME_ZONE = "Africa/Dar_es_Salaam"


def local_date(value):
    """The date in Tanzania of a moment; the backend's naive datetimes are UTC."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt_timezone.utc)
    return value.astimezone(ZoneInfo(TIME_ZONE)).date()


def local_today(now=None):
    return local_date(now or timezone.now())


def require_escalatable(ticket):
    """Refuse an escalation the workflow does not allow; returns the level it would go to."""
    if ticket.status not in ESCALATABLE_STATUSES:
        raise ValidationError(
            f"Only a grievance that is Received, Open or In progress can be escalated; "
            f"this one is {ticket.get_status_display()}."
        )
    level = int(ticket.escalation_level or 0)
    if level >= HQ:
        raise ValidationError("This grievance is already escalated to TASAF HQ, the last level.")
    return level + 1


def escalate(ticket, *, by, reason, automatic, now=None):
    """Moves the ticket up one level and records it; the caller saves the ticket."""
    new_level = require_escalatable(ticket)
    now = now or timezone.now()
    handler = getattr(ticket, "attending_staff", None)
    record = {
        "level": new_level,
        "at": now.isoformat(),
        "by": getattr(by, "username", None),
        "automatic": bool(automatic),
        "reason": (reason or "").strip(),
        "handler": getattr(handler, "username", None),
    }
    ext = dict(ticket.json_ext or {})
    ext["escalations"] = [*(ext.get("escalations") or []), record]
    ticket.json_ext = ext
    ticket.escalation_level = new_level
    ticket.escalated_at = now
    return record


def escalations(ticket):
    return list((ticket.json_ext or {}).get("escalations") or [])


def _right_for_level(level):
    key = {REGION: "grievance_escalation_region_perms", HQ: "grievance_escalation_hq_perms"}.get(int(level))
    perms = TicketConfig.permissions(key) if key else []
    return perms[0] if perms else None


def users_with_right(right):
    from core.models import RoleRight, User, UserRole

    role_ids = RoleRight.filter_queryset().filter(right_id=str(right)).values_list("role_id", flat=True)
    i_user_ids = UserRole.filter_queryset().filter(role_id__in=list(role_ids)).values_list("user_id", flat=True)
    return User.objects.filter(i_user_id__in=list(i_user_ids), validity_to__isnull=True)


def owners(ticket, level=None):
    """The users responsible for the ticket at ``level`` (default: its current level): holders of that
    level's right who may see the ticket's place."""
    from grievance_social_protection.location_scope import get_location_scope

    level = ticket.escalation_level if level is None else level
    right = _right_for_level(level)
    if not right:
        return []
    found = []
    for user in users_with_right(right):
        scope = get_location_scope(user)
        if not scope.restricted or (
            ticket.event_location_id and ticket.event_location_id in scope.allowed_location_ids
        ):
            found.append(user)
    return found


def system_user():
    from core.models import User

    username = TicketConfig.escalation_system_username
    user = User.objects.filter(username=username, *User.filter_validity()).first() if username else None
    if user is None:
        raise ValidationError(
            f"The escalation job needs an existing user: set escalation_system_username (now {username!r})."
        )
    return user


def due_for_escalation(tickets, today):
    """Tickets the daily job should move up, with the reason. ``tickets`` carry ``_expected_resolution_date``
    (gql_queries.annotate_ticket_metrics)."""
    days_at_region = int(TicketConfig.escalation_days_at_region or 0)
    for ticket in tickets:
        level = int(ticket.escalation_level or 0)
        deadline = getattr(ticket, "_expected_resolution_date", None)
        if level == DISTRICT and deadline and deadline < today:
            yield ticket, f"Not resolved by its deadline, {deadline.isoformat()}."
        elif level == REGION and ticket.escalated_at:
            region_deadline = local_date(ticket.escalated_at) + timedelta(days=days_at_region)
            if region_deadline < today:
                yield ticket, (
                    f"Not resolved {days_at_region} days after it was escalated to the region "
                    f"({region_deadline.isoformat()})."
                )


def due_for_warning(tickets, today):
    """Tickets whose handler should hear the deadline is near: within ``escalation_warning_days``, not yet
    warned for this deadline."""
    days = int(TicketConfig.escalation_warning_days or 0)
    if days <= 0:
        return
    for ticket in tickets:
        deadline = getattr(ticket, "_expected_resolution_date", None)
        if (
            int(ticket.escalation_level or 0) == DISTRICT
            and ticket.attending_staff_id
            and deadline
            and today <= deadline <= today + timedelta(days=days)
            and (ticket.json_ext or {}).get("deadline_warning_for") != deadline.isoformat()
        ):
            yield ticket, deadline
