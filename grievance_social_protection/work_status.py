"""Moves a ticket to In progress once someone starts working on it.

Staff work on a grievance by editing it (assigning staff, changing the
priority, category, location and so on), commenting on it or attaching files.
A ticket that is still Received or Open when that happens becomes In progress.
"""

from grievance_social_protection.models import Ticket

NOT_STARTED_STATUSES = {
    Ticket.TicketStatus.RECEIVED,
    Ticket.TicketStatus.OPEN,
}


def is_not_started(status):
    return status in NOT_STARTED_STATUSES


def apply_in_progress_to_update(ticket, obj_data):
    """Set the update payload's status to In progress when the user is working
    on a not-yet-started ticket and has not picked another status themselves."""
    if not ticket or not is_not_started(ticket.status):
        return
    requested = obj_data.get("status")
    if requested in (None, "", ticket.status):
        obj_data["status"] = Ticket.TicketStatus.IN_PROGRESS


def mark_in_progress(ticket):
    """Set a not-yet-started ticket to In progress (caller saves it).
    Returns True when the status changed."""
    if ticket and is_not_started(ticket.status):
        ticket.status = Ticket.TicketStatus.IN_PROGRESS
        return True
    return False
