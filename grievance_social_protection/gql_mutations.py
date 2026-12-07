import graphene
from core.gql.gql_mutations.base_mutation import (
    BaseHistoryModelCreateMutationMixin,
    BaseMutation,
    BaseHistoryModelUpdateMutationMixin,
    BaseHistoryModelDeleteMutationMixin,
)
from core.schema import OpenIMISMutation
from .models import (
    Ticket,
    TicketMutation,
    Comment,
    GrievanceCategory,
    GrievanceType,
    GrievanceChannel,
)
from django.core.exceptions import ValidationError, PermissionDenied
from .apps import TicketConfig
from django.utils.translation import gettext_lazy as _
from .services import (
    TicketService,
    CommentService,
    GrievanceCategoryService,
    GrievanceTypeService,
    GrievanceChannelService,
)
from .validations import user_associated_with_ticket
from .location_scope import ensure_ticket_access
from .sensitive_closure import is_sensitive, sensitive_after_update, ticket_is_sensitive
from .channel_rules import clean_channel_name, require_channel_editable, require_channels_deletable


# The whole workflow. Each move is its own action with its own right:
#   Received/Open -> In progress   Start work, or any edit, comment or attachment (127002)
#   In progress   -> Resolved      Resolve, with what was done and the outcome (127006)
#   Resolved      -> Closed        Confirm and close, with the complainant's confirmation (127011)
#   In progress   -> Closed        Close directly, a routine case (127011 and 127006)
#   Resolved      -> In progress   Send back, with the reason (127011)
#   Closed        -> Open          Reopen (127009)
STATUS_MOVES = {
    Ticket.TicketStatus.RECEIVED: {Ticket.TicketStatus.IN_PROGRESS},
    Ticket.TicketStatus.OPEN: {Ticket.TicketStatus.IN_PROGRESS},
    Ticket.TicketStatus.IN_PROGRESS: {Ticket.TicketStatus.RESOLVED, Ticket.TicketStatus.CLOSED},
    Ticket.TicketStatus.RESOLVED: {Ticket.TicketStatus.CLOSED, Ticket.TicketStatus.IN_PROGRESS},
    Ticket.TicketStatus.CLOSED: set(),
}
# The only status change an edit may make; everything else goes through its action.
EDIT_STATUS_MOVES = {
    Ticket.TicketStatus.RECEIVED: {Ticket.TicketStatus.IN_PROGRESS},
    Ticket.TicketStatus.OPEN: {Ticket.TicketStatus.IN_PROGRESS},
}


def _status_label(status):
    try:
        return Ticket.TicketStatus(status).label
    except ValueError:
        return str(status)


def _require_status_move(ticket, new_status):
    """Refuse a status change the workflow does not allow from the ticket's stored status."""
    if ticket is None or not new_status or str(new_status) == str(ticket.status):
        return
    if new_status not in STATUS_MOVES.get(ticket.status, set()):
        raise ValidationError(
            f"A grievance that is {_status_label(ticket.status)} cannot be set to {_status_label(new_status)}. "
            "Start work first, resolve it, then confirm and close it; use Reopen to reopen it."
        )


def _require_reopenable(ticket):
    """Only a closed grievance can be reopened; one still being worked on is moved by its own actions."""
    if ticket is not None and ticket.status != Ticket.TicketStatus.CLOSED:
        raise ValidationError(
            f"Only a closed grievance can be reopened; this one is {_status_label(ticket.status)}."
        )


def _require_edit_status_move(ticket, new_status):
    """An edit changes status only by starting work; the other moves are actions with their own rights."""
    if not new_status or (ticket is not None and str(new_status) == str(ticket.status)):
        return
    allowed = EDIT_STATUS_MOVES.get(ticket.status, set()) if ticket is not None else {Ticket.TicketStatus.IN_PROGRESS}
    if new_status not in allowed:
        raise ValidationError(
            f"The status cannot be changed to {_status_label(new_status)} by editing. "
            "Use Start work, Resolve, Confirm and close, Send back or Reopen."
        )


def _resolved_by(ticket):
    return ((getattr(ticket, "json_ext", None) or {}).get("resolution") or {}).get("resolved_by")


def _require_close_rights(user, ticket, **data):
    """Close needs 127011; a direct close from In progress also resolves, so it needs 127006 as well."""
    _require_permission(user, "gql_mutation_close_tickets_perms")
    if ticket is not None and ticket.status != Ticket.TicketStatus.RESOLVED:
        _require_permission(user, "gql_mutation_resolve_grievance_perms")
    _require_status_move(ticket, Ticket.TicketStatus.CLOSED)
    _require_sensitive_closure_approval(user, ticket, **data)


def _context_user(info):
    return getattr(getattr(info, "context", None), "user", None)


def _require_permission(user, field):
    if user is None or not user.has_perms(TicketConfig.permissions(field)):
        raise PermissionDenied(_("grievance.unauthorized"))


def _require_comment_access(user, ticket_id):
    _require_ticket_access(user, ticket_id)
    if user is not None and user.has_perms(
        TicketConfig.permissions("gql_mutation_create_comment_perms")
    ):
        return
    if user_associated_with_ticket(user, ticket_id):
        return
    raise PermissionDenied(_("grievance.unauthorized"))


def _require_ticket_access(user, ticket_id):
    ticket = Ticket.objects.filter(id=ticket_id).first()
    ensure_ticket_access(user, ticket)
    return ticket


def _require_sensitive_closure_approval(user, ticket=None, **data):
    """Resolving/closing a sensitive ticket needs the approval right, and not as its own handler.

    Sensitive before or after this mutation's priority/flags changes counts, so a ticket cannot be
    downgraded and closed in one step.
    """
    if ticket is not None:
        sensitive = ticket_is_sensitive(ticket) or sensitive_after_update(ticket, data)
    else:
        sensitive = is_sensitive(data.get("priority"), data.get("flags"))
    if not sensitive:
        return
    _require_permission(user, "gql_mutation_approve_sensitive_closure_perms")
    if ticket is not None and ticket.attending_staff_id is not None \
            and ticket.attending_staff_id == getattr(user, "id", None):
        raise PermissionDenied(_("This grievance is assigned to you, so another person must close it."))
    if ticket is not None and _resolved_by(ticket) \
            and _resolved_by(ticket) == getattr(user, "username", None):
        raise PermissionDenied(_("You resolved this grievance, so another person must close it."))


def _require_sensitivity_kept(user, ticket, **data):
    """Only a sensitive-closure approver may change priority/flags so a sensitive ticket no longer is."""
    if ticket_is_sensitive(ticket) and not sensitive_after_update(ticket, data):
        _require_permission(user, "gql_mutation_approve_sensitive_closure_perms")


def _require_assign_if_handler_changes(user, ticket=None, **data):
    """Choosing or changing who handles a grievance needs the assign right, not only the update right."""
    if "attending_staff_id" not in data:
        return
    requested = data.get("attending_staff_id")
    current = getattr(ticket, "attending_staff_id", None) if ticket is not None else None
    if str(requested or "") == str(current or ""):
        return
    _require_permission(user, "gql_mutation_assign_tickets_perms")


class CreateTicketInputType(OpenIMISMutation.Input):
    class TicketStatusEnum(graphene.Enum):
        RECEIVED = Ticket.TicketStatus.RECEIVED
        OPEN = Ticket.TicketStatus.OPEN
        IN_PROGRESS = Ticket.TicketStatus.IN_PROGRESS
        RESOLVED = Ticket.TicketStatus.RESOLVED
        CLOSED = Ticket.TicketStatus.CLOSED

    key = graphene.String(required=False)
    title = graphene.String(required=False)
    description = graphene.String(required=False)
    reporter_type = graphene.String(required=False, max_lenght=255)
    reporter_id = graphene.String(required=False, max_lenght=255)
    attending_staff_id = graphene.UUID(required=False)
    date_of_incident = graphene.Date(required=False)
    status = graphene.Field(TicketStatusEnum, required=False)
    priority = graphene.String(required=False)
    due_date = graphene.Date(required=False)
    category = graphene.String(required=True)
    flags = graphene.String(required=False)
    channel = graphene.String(required=False)
    consent_given = graphene.Boolean(required=False)
    json_ext = graphene.types.json.JSONString(required=False)
    resolution = graphene.String(required=False)
    event_location_id = graphene.Int(required=False)
    region_id = graphene.Int(required=False)
    district_id = graphene.Int(required=False)
    ward_id = graphene.Int(required=False)
    village_id = graphene.Int(required=False)
    external_reporter_first_name = graphene.String(required=False)
    external_reporter_last_name = graphene.String(required=False)
    external_reporter_phone = graphene.String(required=False)
    external_reporter_email = graphene.String(required=False)
    external_reporter_location_id = graphene.Int(required=False)
    external_reporter_region_id = graphene.Int(required=False)
    external_reporter_district_id = graphene.Int(required=False)
    external_reporter_ward_id = graphene.Int(required=False)
    external_reporter_village_id = graphene.Int(required=False)


class UpdateTicketInputType(CreateTicketInputType):
    id = graphene.UUID(required=True)


class ResolveGrievanceByCommentInputType(OpenIMISMutation.Input):
    id = graphene.UUID(required=True)


class CloseTicketInputType(OpenIMISMutation.Input):
    id = graphene.UUID(required=True)
    title = graphene.String(required=False)
    description = graphene.String(required=False)
    attending_staff_id = graphene.UUID(required=False)
    date_of_incident = graphene.Date(required=False)
    priority = graphene.String(required=False)
    due_date = graphene.Date(required=False)
    category = graphene.String(required=False)
    flags = graphene.String(required=False)
    channel = graphene.String(required=False)
    resolution = graphene.String(required=False)
    event_location_id = graphene.Int(required=False)
    region_id = graphene.Int(required=False)
    district_id = graphene.Int(required=False)
    ward_id = graphene.Int(required=False)
    village_id = graphene.Int(required=False)
    commenter_type = graphene.String(required=False, max_lenght=255)
    commenter_id = graphene.String(required=False, max_lenght=255)
    comment = graphene.String(required=True)


class CreateCommentInputType(OpenIMISMutation.Input):
    ticket_id = graphene.UUID(required=True)
    commenter_type = graphene.String(required=False, max_lenght=255)
    commenter_id = graphene.String(required=False, max_lenght=255)
    comment = graphene.String(required=True)


class CreateTicketMutation(BaseHistoryModelCreateMutationMixin, BaseMutation):
    _mutation_class = "CreateTicketMutation"
    _mutation_module = "grievance_social_protection"
    _model = Ticket

    @classmethod
    def _authorize_create(cls, user, **data):
        _require_permission(user, "gql_mutation_create_tickets_perms")
        _require_assign_if_handler_changes(user, **data)

    @classmethod
    def mutate_and_get_payload(cls, root, info, **data):
        cls._authorize_create(_context_user(info), **data)
        return super().mutate_and_get_payload(root, info, **data)

    @classmethod
    def _validate_mutation(cls, user, **data):
        super()._validate_mutation(user, **data)
        cls._authorize_create(user, **data)

    @classmethod
    def _mutate(cls, user, **data):
        client_mutation_id = data.pop("client_mutation_id")
        if "client_mutation_label" in data:
            data.pop("client_mutation_label")

        # a new grievance is always Received, whatever the caller sent
        data["status"] = Ticket.TicketStatus.RECEIVED
        service = TicketService(user)
        response = service.create(data)
        if not response["success"]:
            return response
        if client_mutation_id:
            ticket_id = response["data"]["id"]
            ticket = Ticket.objects.get(id=ticket_id)
            TicketMutation.object_mutated(
                user, client_mutation_id=client_mutation_id, ticket=ticket
            )

        return None

    class Input(CreateTicketInputType):
        pass


class UpdateTicketMutation(BaseHistoryModelUpdateMutationMixin, BaseMutation):
    _mutation_class = "UpdateTicketMutation"
    _mutation_module = "grievance_social_protection"
    _model = Ticket

    @classmethod
    def _authorize_update(cls, user, **data):
        _require_permission(user, "gql_mutation_update_tickets_perms")
        ticket = _require_ticket_access(user, data["id"]) if data.get("id") else None
        _require_assign_if_handler_changes(user, ticket, **data)
        _require_edit_status_move(ticket, data.get("status"))
        if ticket is not None:
            _require_sensitivity_kept(user, ticket, **data)

    @classmethod
    def mutate_and_get_payload(cls, root, info, **data):
        cls._authorize_update(_context_user(info), **data)
        return super().mutate_and_get_payload(root, info, **data)

    @classmethod
    def _validate_mutation(cls, user, **data):
        super()._validate_mutation(user, **data)
        cls._authorize_update(user, **data)

    @classmethod
    def _mutate(cls, user, **data):
        client_mutation_id = data.pop("client_mutation_id")
        if "client_mutation_label" in data:
            data.pop("client_mutation_label")

        service = TicketService(user)
        response = service.update(data)
        if not response["success"]:
            return response
        if client_mutation_id:
            ticket_id = response["data"]["id"]
            ticket = Ticket.objects.get(id=ticket_id)
            TicketMutation.object_mutated(
                user, client_mutation_id=client_mutation_id, ticket=ticket
            )
        return None

    class Input(UpdateTicketInputType):
        pass


class DeleteTicketMutation(BaseHistoryModelDeleteMutationMixin, BaseMutation):
    _mutation_class = "DeleteTicketMutation"
    _mutation_module = "grievance_social_protection"
    _model = Ticket

    @classmethod
    def _validate_mutation(cls, user, **data):
        super()._validate_mutation(user, **data)
        _require_permission(user, "gql_mutation_delete_tickets_perms")
        for ticket_id in data.get("ids", []):
            _require_ticket_access(user, ticket_id)

    class Input(OpenIMISMutation.Input):
        ids = graphene.List(graphene.UUID)


class CreateCommentMutation(BaseHistoryModelCreateMutationMixin, BaseMutation):
    _mutation_class = "CreateCommentMutation"
    _mutation_module = "grievance_social_protection"
    _model = Comment

    @classmethod
    def mutate_and_get_payload(cls, root, info, **data):
        _require_comment_access(_context_user(info), data.get("ticket_id"))
        return super().mutate_and_get_payload(root, info, **data)

    @classmethod
    def _validate_mutation(cls, user, **data):
        super()._validate_mutation(user, **data)
        _require_comment_access(user, data.get("ticket_id"))

    @classmethod
    def _mutate(cls, user, **data):
        if "client_mutation_id" in data:
            data.pop("client_mutation_id")
        if "client_mutation_label" in data:
            data.pop("client_mutation_label")

        if "commenter_type" in data:
            data["commenter_type"] = data.get("commenter_type", "").lower()
        service = CommentService(user)
        response = service.create(data)

        if not response["success"]:
            return response
        return None

    class Input(CreateCommentInputType):
        pass


class ResolveGrievanceByCommentMutation(
    BaseHistoryModelUpdateMutationMixin, BaseMutation
):
    _mutation_class = "ResolveGrievanceByCommentMutation"
    _mutation_module = "grievance_social_protection"
    _model = Comment

    @classmethod
    def mutate_and_get_payload(cls, root, info, **data):
        cls._authorize(_context_user(info), **data)
        return super().mutate_and_get_payload(root, info, **data)

    @classmethod
    def _authorize(cls, user, **data):
        # Marks a comment as the resolution and closes: resolve and close in one step, so both rights.
        _require_permission(user, "gql_mutation_resolve_grievance_perms")
        comment = Comment.objects.filter(id=data.get("id")).select_related("ticket").first()
        if comment is None:
            _require_permission(user, "gql_mutation_close_tickets_perms")
            return
        ensure_ticket_access(user, comment.ticket)
        _require_close_rights(user, comment.ticket)

    @classmethod
    def _validate_mutation(cls, user, **data):
        super()._validate_mutation(user, **data)
        cls._authorize(user, **data)

    @classmethod
    def _mutate(cls, user, **data):
        client_mutation_id = data.pop("client_mutation_id")
        if "client_mutation_label" in data:
            data.pop("client_mutation_label")

        service = CommentService(user)
        response = service.resolve_grievance_by_comment(data)
        if client_mutation_id:
            comment_id = data.get("id")
            ticket = Comment.objects.get(id=comment_id).ticket
            TicketMutation.object_mutated(
                user, client_mutation_id=client_mutation_id, ticket=ticket
            )

        if not response["success"]:
            return response
        return None

    class Input(ResolveGrievanceByCommentInputType):
        pass


class ReopenTicketMutation(BaseHistoryModelUpdateMutationMixin, BaseMutation):
    _mutation_class = "ReopenTicketMutation"
    _mutation_module = "grievance_social_protection"
    _model = Ticket

    @classmethod
    def mutate_and_get_payload(cls, root, info, **data):
        _require_permission(_context_user(info), "gql_mutation_reopen_tickets_perms")
        _require_reopenable(_require_ticket_access(_context_user(info), data.get("id")))
        return super().mutate_and_get_payload(root, info, **data)

    @classmethod
    def _validate_mutation(cls, user, **data):
        super()._validate_mutation(user, **data)
        _require_permission(user, "gql_mutation_reopen_tickets_perms")
        _require_reopenable(_require_ticket_access(user, data.get("id")))

    @classmethod
    def _mutate(cls, user, **data):
        client_mutation_id = data.pop("client_mutation_id")
        if "client_mutation_label" in data:
            data.pop("client_mutation_label")

        service = TicketService(user)
        response = service.reopen_ticket(data)
        if client_mutation_id:
            ticket_id = data.get("id")
            ticket = Ticket.objects.get(id=ticket_id)
            TicketMutation.object_mutated(
                user, client_mutation_id=client_mutation_id, ticket=ticket
            )

        if not response["success"]:
            return response
        return None

    class Input(ResolveGrievanceByCommentInputType):
        pass


class CloseTicketMutation(BaseHistoryModelUpdateMutationMixin, BaseMutation):
    _mutation_class = "CloseTicketMutation"
    _mutation_module = "grievance_social_protection"
    _model = Ticket

    @classmethod
    def _authorize_close(cls, user, **data):
        _require_permission(user, "gql_mutation_close_tickets_perms")
        ticket = _require_ticket_access(user, data.get("id"))
        _require_assign_if_handler_changes(user, ticket, **data)
        if ticket is not None:
            _require_sensitivity_kept(user, ticket, **data)
        _require_close_rights(user, ticket, **data)

    @classmethod
    def mutate_and_get_payload(cls, root, info, **data):
        cls._authorize_close(_context_user(info), **data)
        return super().mutate_and_get_payload(root, info, **data)

    @classmethod
    def _validate_mutation(cls, user, **data):
        super()._validate_mutation(user, **data)
        cls._authorize_close(user, **data)

    @classmethod
    def _mutate(cls, user, **data):
        client_mutation_id = data.pop("client_mutation_id")
        if "client_mutation_label" in data:
            data.pop("client_mutation_label")
        if "commenter_type" in data and data["commenter_type"]:
            data["commenter_type"] = data.get("commenter_type", "").lower()

        service = TicketService(user)
        response = service.close_ticket(data)
        if client_mutation_id:
            ticket_id = data.get("id")
            ticket = Ticket.objects.get(id=ticket_id)
            TicketMutation.object_mutated(
                user, client_mutation_id=client_mutation_id, ticket=ticket
            )

        if not response["success"]:
            return response
        return None

    class Input(CloseTicketInputType):
        pass


class ResolveTicketMutation(BaseHistoryModelUpdateMutationMixin, BaseMutation):
    """In progress -> Resolved: what was done, the outcome and how the complainant was told."""

    _mutation_class = "ResolveTicketMutation"
    _mutation_module = "grievance_social_protection"
    _model = Ticket

    @classmethod
    def _authorize(cls, user, **data):
        _require_permission(user, "gql_mutation_resolve_grievance_perms")
        ticket = _require_ticket_access(user, data.get("id"))
        if ticket is not None and ticket.status != Ticket.TicketStatus.IN_PROGRESS:
            raise ValidationError(
                f"Only a grievance in progress can be resolved; this one is {_status_label(ticket.status)}."
            )

    @classmethod
    def mutate_and_get_payload(cls, root, info, **data):
        cls._authorize(_context_user(info), **data)
        return super().mutate_and_get_payload(root, info, **data)

    @classmethod
    def _validate_mutation(cls, user, **data):
        super()._validate_mutation(user, **data)
        cls._authorize(user, **data)

    @classmethod
    def _mutate(cls, user, **data):
        return _run_ticket_action(user, TicketService(user).resolve_ticket, data)

    class Input(OpenIMISMutation.Input):
        id = graphene.UUID(required=True)
        comment = graphene.String(required=True)
        outcome = graphene.String(required=True)
        complainant_informed = graphene.String(required=False)


class SendBackTicketMutation(BaseHistoryModelUpdateMutationMixin, BaseMutation):
    """Resolved -> In progress: the complainant says it is not fixed. Needs the close right, since the
    person who confirms a resolution is the one who can turn it down."""

    _mutation_class = "SendBackTicketMutation"
    _mutation_module = "grievance_social_protection"
    _model = Ticket

    @classmethod
    def _authorize(cls, user, **data):
        _require_permission(user, "gql_mutation_close_tickets_perms")
        ticket = _require_ticket_access(user, data.get("id"))
        if ticket is not None and ticket.status != Ticket.TicketStatus.RESOLVED:
            raise ValidationError(
                f"Only a resolved grievance can be sent back; this one is {_status_label(ticket.status)}."
            )

    @classmethod
    def mutate_and_get_payload(cls, root, info, **data):
        cls._authorize(_context_user(info), **data)
        return super().mutate_and_get_payload(root, info, **data)

    @classmethod
    def _validate_mutation(cls, user, **data):
        super()._validate_mutation(user, **data)
        cls._authorize(user, **data)

    @classmethod
    def _mutate(cls, user, **data):
        return _run_ticket_action(user, TicketService(user).send_back_ticket, data)

    class Input(OpenIMISMutation.Input):
        id = graphene.UUID(required=True)
        reason = graphene.String(required=True)


class EscalateTicketMutation(BaseHistoryModelUpdateMutationMixin, BaseMutation):
    """Moves a grievance up one level by hand (district -> region -> TASAF HQ), with a reason. The daily job
    escalates overdue ones on its own (escalation.py)."""

    _mutation_class = "EscalateTicketMutation"
    _mutation_module = "grievance_social_protection"
    _model = Ticket

    @classmethod
    def _authorize(cls, user, **data):
        from grievance_social_protection.escalation import require_escalatable

        _require_permission(user, "gql_mutation_escalate_tickets_perms")
        ticket = _require_ticket_access(user, data.get("id"))
        if ticket is not None:
            require_escalatable(ticket)
        if not (data.get("reason") or "").strip():
            raise ValidationError("Say why the grievance is escalated.")

    @classmethod
    def mutate_and_get_payload(cls, root, info, **data):
        cls._authorize(_context_user(info), **data)
        return super().mutate_and_get_payload(root, info, **data)

    @classmethod
    def _validate_mutation(cls, user, **data):
        super()._validate_mutation(user, **data)
        cls._authorize(user, **data)

    @classmethod
    def _mutate(cls, user, **data):
        data.pop("automatic", None)  # only the daily job escalates automatically
        return _run_ticket_action(user, TicketService(user).escalate_ticket, data)

    class Input(OpenIMISMutation.Input):
        id = graphene.UUID(required=True)
        reason = graphene.String(required=True)


def _run_ticket_action(user, action, data):
    client_mutation_id = data.pop("client_mutation_id", None)
    data.pop("client_mutation_label", None)
    response = action(data)
    if client_mutation_id:
        ticket = Ticket.objects.get(id=data.get("id"))
        TicketMutation.object_mutated(user, client_mutation_id=client_mutation_id, ticket=ticket)
    if not response["success"]:
        return response
    return None


# ── GrievanceCategory mutations ──────────────────────────────────────────────

class GrievanceCategoryInputType(OpenIMISMutation.Input):
    id = graphene.String(required=False)
    code = graphene.String(required=False)
    name = graphene.String(required=True)
    timeline = graphene.Int(required=False)
    is_active = graphene.Boolean(required=False, default_value=True)


class CreateGrievanceCategoryMutation(BaseHistoryModelCreateMutationMixin, BaseMutation):
    _mutation_class = "CreateGrievanceCategoryMutation"
    _mutation_module = "grievance_social_protection"
    _model = GrievanceCategory

    @classmethod
    def _validate_mutation(cls, user, **data):
        super()._validate_mutation(user, **data)
        _require_permission(user, "gql_mutation_create_grievance_categories_perms")

    @classmethod
    def _mutate(cls, user, **data):
        data.pop("client_mutation_id", None)
        data.pop("client_mutation_label", None)
        service = GrievanceCategoryService(user)
        response = service.create(data)
        if not response["success"]:
            return response
        return None

    class Input(GrievanceCategoryInputType):
        pass


class UpdateGrievanceCategoryMutation(BaseHistoryModelUpdateMutationMixin, BaseMutation):
    _mutation_class = "UpdateGrievanceCategoryMutation"
    _mutation_module = "grievance_social_protection"
    _model = GrievanceCategory

    @classmethod
    def _validate_mutation(cls, user, **data):
        super()._validate_mutation(user, **data)
        _require_permission(user, "gql_mutation_update_grievance_categories_perms")

    @classmethod
    def _mutate(cls, user, **data):
        data.pop("client_mutation_id", None)
        data.pop("client_mutation_label", None)
        service = GrievanceCategoryService(user)
        response = service.update(data)
        if not response["success"]:
            return response
        return None

    class Input(GrievanceCategoryInputType):
        id = graphene.String(required=True)


class DeleteGrievanceCategoryMutation(BaseHistoryModelDeleteMutationMixin, BaseMutation):
    _mutation_class = "DeleteGrievanceCategoryMutation"
    _mutation_module = "grievance_social_protection"
    _model = GrievanceCategory

    @classmethod
    def _validate_mutation(cls, user, **data):
        super()._validate_mutation(user, **data)
        _require_permission(user, "gql_mutation_delete_grievance_categories_perms")
        for cat_id in data.get("ids", []):
            if GrievanceType.objects.filter(category_id=cat_id, is_deleted=False).exists():
                raise ValidationError(
                    "Cannot delete a category that has associated types. "
                    "Delete or reassign the types first."
                )

    class Input(OpenIMISMutation.Input):
        ids = graphene.List(graphene.UUID)


# ── GrievanceType mutations ───────────────────────────────────────────────────

class GrievanceTypeInputType(OpenIMISMutation.Input):
    id = graphene.String(required=False)
    code = graphene.String(required=False)
    name = graphene.String(required=True)
    is_active = graphene.Boolean(required=False, default_value=True)
    category_id = graphene.String(required=False)


class CreateGrievanceTypeMutation(BaseHistoryModelCreateMutationMixin, BaseMutation):
    _mutation_class = "CreateGrievanceTypeMutation"
    _mutation_module = "grievance_social_protection"
    _model = GrievanceType

    @classmethod
    def _validate_mutation(cls, user, **data):
        super()._validate_mutation(user, **data)
        _require_permission(user, "gql_mutation_create_grievance_types_perms")

    @classmethod
    def _mutate(cls, user, **data):
        data.pop("client_mutation_id", None)
        data.pop("client_mutation_label", None)
        service = GrievanceTypeService(user)
        response = service.create(data)
        if not response["success"]:
            return response
        return None

    class Input(GrievanceTypeInputType):
        pass


class UpdateGrievanceTypeMutation(BaseHistoryModelUpdateMutationMixin, BaseMutation):
    _mutation_class = "UpdateGrievanceTypeMutation"
    _mutation_module = "grievance_social_protection"
    _model = GrievanceType

    @classmethod
    def _validate_mutation(cls, user, **data):
        super()._validate_mutation(user, **data)
        _require_permission(user, "gql_mutation_update_grievance_types_perms")

    @classmethod
    def _mutate(cls, user, **data):
        data.pop("client_mutation_id", None)
        data.pop("client_mutation_label", None)
        service = GrievanceTypeService(user)
        response = service.update(data)
        if not response["success"]:
            return response
        return None

    class Input(GrievanceTypeInputType):
        id = graphene.String(required=True)


class DeleteGrievanceTypeMutation(BaseHistoryModelDeleteMutationMixin, BaseMutation):
    _mutation_class = "DeleteGrievanceTypeMutation"
    _mutation_module = "grievance_social_protection"
    _model = GrievanceType

    @classmethod
    def _validate_mutation(cls, user, **data):
        super()._validate_mutation(user, **data)
        _require_permission(user, "gql_mutation_delete_grievance_types_perms")

    class Input(OpenIMISMutation.Input):
        ids = graphene.List(graphene.UUID)


# ── GrievanceChannel mutations ────────────────────────────────────────────────

class GrievanceChannelInputType(OpenIMISMutation.Input):
    id = graphene.String(required=False)
    code = graphene.String(required=False)
    name = graphene.String(required=True)
    is_active = graphene.Boolean(required=False, default_value=True)


class CreateGrievanceChannelMutation(BaseHistoryModelCreateMutationMixin, BaseMutation):
    _mutation_class = "CreateGrievanceChannelMutation"
    _mutation_module = "grievance_social_protection"
    _model = GrievanceChannel

    @classmethod
    def _validate_mutation(cls, user, **data):
        super()._validate_mutation(user, **data)
        _require_permission(user, "gql_mutation_create_grievance_channels_perms")
        clean_channel_name(data.get("name"))

    @classmethod
    def _mutate(cls, user, **data):
        data.pop("client_mutation_id", None)
        data.pop("client_mutation_label", None)
        data["name"] = clean_channel_name(data.get("name"))
        service = GrievanceChannelService(user)
        response = service.create(data)
        if not response["success"]:
            return response
        return None

    class Input(GrievanceChannelInputType):
        pass


class UpdateGrievanceChannelMutation(BaseHistoryModelUpdateMutationMixin, BaseMutation):
    _mutation_class = "UpdateGrievanceChannelMutation"
    _mutation_module = "grievance_social_protection"
    _model = GrievanceChannel

    @classmethod
    def _validate_mutation(cls, user, **data):
        super()._validate_mutation(user, **data)
        _require_permission(user, "gql_mutation_update_grievance_channels_perms")
        require_channel_editable(data.get("id"))
        clean_channel_name(data.get("name"), exclude_id=data.get("id"))

    @classmethod
    def _mutate(cls, user, **data):
        data.pop("client_mutation_id", None)
        data.pop("client_mutation_label", None)
        data["name"] = clean_channel_name(data.get("name"), exclude_id=data.get("id"))
        service = GrievanceChannelService(user)
        response = service.update(data)
        if not response["success"]:
            return response
        return None

    class Input(GrievanceChannelInputType):
        id = graphene.String(required=True)


class DeleteGrievanceChannelMutation(BaseHistoryModelDeleteMutationMixin, BaseMutation):
    _mutation_class = "DeleteGrievanceChannelMutation"
    _mutation_module = "grievance_social_protection"
    _model = GrievanceChannel

    @classmethod
    def _validate_mutation(cls, user, **data):
        super()._validate_mutation(user, **data)
        _require_permission(user, "gql_mutation_delete_grievance_channels_perms")
        require_channels_deletable(data.get("ids"))

    class Input(OpenIMISMutation.Input):
        ids = graphene.List(graphene.UUID)


# class CreateTicketAttachmentMutation(OpenIMISMutation):
#     _mutation_module = "grievance_social_protection"
#     _mutation_class = "CreateTicketAttachmentMutation"
#
#     class Input(AttachmentInputType):
#         pass
#
#     @classmethod
#     def async_mutate(cls, user, **data):
#         ticket = None
#         try:
#             if user.is_anonymous or not user.has_perms(TicketConfig.gql_mutation_update_tickets_perms):
#                 raise PermissionDenied(_("unauthorized"))
#             if "client_mutation_id" in data:
#                 data.pop('client_mutation_id')
#             if "client_mutation_label" in data:
#                 data.pop('client_mutation_label')
#             ticket_uuid = data.pop('ticket_uuid')
#             queryset = Ticket.objects.filter(*filter_validity())
#             ticket = queryset.filter(uuid=ticket_uuid).first()
#             if not ticket:
#                 raise PermissionDenied(_("unathorized"))
#             create_attachment(ticket.id, data)
#             return None
#         except Exception as exc:
#             return [{
#                 'message': _("ticket.mutation.failed_to_attach_document"),
#                 'detail': str(exc)}]


# class UpdateTicketAttachmentMutation(OpenIMISMutation):
#     _mutation_module = "grievance_social_protection"
#     _mutation_class = "UpdateTicketAttachmentMutation"
#
#     class Input(BaseAttachmentInputType):
#         pass
#
#     @classmethod
#     def async_mutate(cls, user, **data):
#
#         try:
#             if not user.has_perms(TicketConfig.gql_mutation_update_tickets_perms):
#                 raise PermissionDenied(_("unauthorized"))
#             # get ticketattachment uuid
#             ticketattachment_uuid = data.pop('uuid')
#             queryset = TicketAttachment.objects.filter(*filter_validity())
#             if ticketattachment_uuid:
#                 # fetch ticketattachment uuid
#                 ticketattachment = queryset.filter(uuid=ticketattachment_uuid).first()
#                 [setattr(ticketattachment, key, data[key]) for key in data]
#             else:
#                 # raise an error if uuid is not valid or does not exist
#                 raise PermissionDenied(_("unauthorized"))
#             # saves update dta
#             ticketattachment.save()
#             return None
#         except Exception as exc:
#             return [{
#
#                 'message': _("ticket.mutation.failed_to_attach_document"),
#                 'detail': str(exc)}]

# class BaseAttachment:
#     id = graphene.String(required=False, read_only=True)
#     uuid = graphene.String(required=False)
#     filename = graphene.String(required=False)
#     mime_type = graphene.String(required=False)
#     url = graphene.String(required=False)
#     date = graphene.Date(required=False)


# class BaseAttachmentInputType(BaseAttachment, OpenIMISMutation.Input):
#     """
#     Ticket attachment (without the document), used on its own
#     """
#     ticket_uuid = graphene.String(required=False)
#
#
# class Attachment(BaseAttachment):
#     document = graphene.String(required=False)


# class TicketAttachmentInputType(Attachment, InputObjectType):
#     """
#     Ticket attachment, used nested in claim object
#     """
#     pass


# class AttachmentInputType(Attachment, OpenIMISMutation.Input):
#     """
#     Ticket attachment, used on its own
#     """
#     ticket_uuid = graphene.String(required=False)


# def create_file(date, ticket_id, document):
#     date_iso = date.isoformat()
#     root = TicketConfig.tickets_attachments_root_path
#     file_dir = '%s/%s/%s/%s' % (
#         date_iso[0:4],
#         date_iso[5:7],
#         date_iso[8:10],
#         ticket_id
#     )
#
#     file_path = '%s/%s' % (file_dir, uuid.uuid4())
#     pathlib.Path('%s/%s' % (root, file_dir)).mkdir(parents=True, exist_ok=True)
#     f = open('%s/%s' % (root, file_path), "xb")
#     f.write(base64.b64decode(document))
#     f.close()
#     return file_path
#
#
# def create_attachment(ticket_id, data):
#     if "client_mutation_id" in data:
#         data.pop('client_mutation_id')
#     # Check if client_mutation_label is passed in data
#     if "client_mutation_label" in data:
#         data.pop('client_mutation_label')
#     data['ticket_id'] = ticket_id
#     now = timezone.now()
#     if TicketConfig.tickets_attachments_root_path:
#         data['url'] = create_file(now, ticket_id, data.pop('document'))
#     data['validity_from'] = now
#     attachment = TicketAttachment.objects.create(**data)
#     attachment.save()
#     return attachment
#
#
# def create_attachments(ticket_id, attachments):
#     for attachment in attachments:
#         create_attachment(ticket_id, attachment)
