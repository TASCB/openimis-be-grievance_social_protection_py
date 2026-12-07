import logging

from grievance_social_protection import escalation
from grievance_social_protection.gql_queries import annotate_ticket_metrics
from grievance_social_protection.models import Ticket

logger = logging.getLogger(__name__)


def escalate_overdue_grievances(today=None, dry_run=False, queryset=None):
    """The daily escalation run (escalation.py): escalates unresolved grievances past their deadline and warns
    handlers of deadlines coming up. Run by the scheduler (SCHEDULER_JOBS) or ``manage.py escalate_grievances``.
    Returns what it did (or, with ``dry_run``, would do) as ``{"escalated": [...], "warned": [...]}``.
    ``queryset`` limits the run to some tickets (checks and tests); by default all of them."""
    from grievance_social_protection.services import TicketService

    today = today or escalation.local_today()
    tickets = list(
        annotate_ticket_metrics(
            (queryset if queryset is not None else Ticket.objects)
            .filter(is_deleted=False, status__in=escalation.ESCALATABLE_STATUSES)
            .select_related("attending_staff")
        )
    )
    done = {"escalated": [], "warned": []}
    escalated_ids = set()
    service = None if dry_run else TicketService(escalation.system_user())

    for ticket, reason in list(escalation.due_for_escalation(tickets, today)):
        entry = {"code": ticket.code, "to": escalation.level_name(int(ticket.escalation_level or 0) + 1)}
        if not dry_run:
            result = service.escalate_ticket({"id": ticket.id, "reason": reason, "automatic": True})
            if not result.get("success"):
                logger.error("grievance escalation: %s failed: %s", ticket.code, result.get("detail"))
                continue
        done["escalated"].append(entry)
        escalated_ids.add(ticket.id)

    for ticket, deadline in list(escalation.due_for_warning(tickets, today)):
        if ticket.id in escalated_ids:
            continue
        if not dry_run:
            result = service.warn_deadline({"id": ticket.id, "deadline": deadline})
            if not result.get("success"):
                logger.error("grievance deadline warning: %s failed: %s", ticket.code, result.get("detail"))
                continue
        done["warned"].append({"code": ticket.code, "deadline": deadline.isoformat()})

    logger.info(
        "grievance escalation run %s: %s escalated, %s warned%s",
        today, len(done["escalated"]), len(done["warned"]), " (dry run)" if dry_run else "",
    )
    return done
