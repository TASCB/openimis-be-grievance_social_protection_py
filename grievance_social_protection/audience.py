"""Who should hear about a grievance: staff holding a right whose locations cover the grievance's place.

Used by the escalation owners (escalation.py) and the notifications module's grievance adapter.
"""
from grievance_social_protection.location_scope import get_location_scope


def users_with_right(right):
    from core.models import RoleRight, User, UserRole

    role_ids = RoleRight.filter_queryset().filter(right_id=str(right)).values_list("role_id", flat=True)
    i_user_ids = UserRole.filter_queryset().filter(role_id__in=list(role_ids)).values_list("user_id", flat=True)
    return User.objects.filter(i_user_id__in=list(i_user_ids), validity_to__isnull=True)


def covers(user, ticket):
    """Whether the user may see the ticket's place: no location limit, or the place is within theirs."""
    scope = get_location_scope(user)
    return not scope.restricted or (
        bool(ticket.event_location_id) and ticket.event_location_id in scope.allowed_location_ids
    )


def staff_for_ticket(ticket, right):
    """Users holding ``right`` who cover the ticket's place."""
    if not right:
        return []
    return [user for user in users_with_right(right) if covers(user, ticket)]
