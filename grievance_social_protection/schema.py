import graphene
from django.contrib.auth.models import AnonymousUser
from core.schema import OrderedDjangoFilterConnectionField
from core.schema import signal_mutation_module_validate
from django.db.models import Q
import graphene_django_optimizer as gql_optimizer
from core.utils import append_validity_filter
from .apps import MODULE_NAME
from .gql_queries import *
from .gql_mutations import *
from graphql_relay import from_global_id
from django.utils.translation import gettext_lazy as _
from .gql_queries import GrievanceTypeGQL, GrievanceCategoryGQL, GrievanceChannelGQL, can_view_any_report
from .models import TicketAttachment
from .location_scope import location_subtree_ids, ticket_queryset_for_user
from .household_complainant import search_household_beneficiaries, search_legacy_households


def setup_permission_fields(*lists):
    """Every right on the given setup lists ("categories", "types", "channels")."""
    return tuple(
        f"gql_{action}_grievance_{name}_perms"
        for name in lists
        for action in ("query", "mutation_create", "mutation_update", "mutation_delete")
    )


GRIEVANCE_CONFIG_PERMISSION_FIELDS = (
    "gql_query_tickets_perms",
    "gql_mutation_create_tickets_perms",
    "gql_mutation_update_tickets_perms",
    *setup_permission_fields("categories", "types", "channels"),
)

# Who may read a setup list's entries: anyone who can view grievances, since filing picks from the
# lists, and anyone holding a right on that list. The type form picks a category, so type rights
# read categories too.
SETUP_LIST_READERS = {
    "categories": ("gql_query_tickets_perms", *setup_permission_fields("categories", "types")),
    "types": ("gql_query_tickets_perms", *setup_permission_fields("types")),
    "channels": ("gql_query_tickets_perms", *setup_permission_fields("channels")),
}


def _require_location_filter_access(user):
    """The area pickers serve the grievance list and the reports, so either right opens them."""
    if user.has_perms(TicketConfig.permissions("gql_query_tickets_perms")) or can_view_any_report(user):
        return
    raise PermissionDenied(_("grievance.unauthorized"))


def _require_setup_list_access(user, name):
    if not any(user.has_perms(TicketConfig.permissions(field)) for field in SETUP_LIST_READERS[name]):
        raise PermissionDenied(_("grievance.unauthorized"))


def can_access_grievance_config(user):
    if (
        user is None
        or isinstance(user, AnonymousUser)
        or not getattr(user, "is_authenticated", False)
    ):
        return False
    return any(
        user.has_perms(TicketConfig.permissions(field))
        for field in GRIEVANCE_CONFIG_PERMISSION_FIELDS
    )


class Query(graphene.ObjectType):
    tickets = OrderedDjangoFilterConnectionField(
        TicketGQLType,
        orderBy=graphene.List(of_type=graphene.String),
        show_history=graphene.Boolean(),
        client_mutation_id=graphene.String(),
        ticket_version=graphene.Int(),
        location_id=graphene.Int(),
        region_id=graphene.Int(),
        district_id=graphene.Int(),
        ward_id=graphene.Int(),
        village_id=graphene.Int(),
        overdue=graphene.Boolean(),
        reporter_kind=graphene.String(),
    )

    ticketsStr = OrderedDjangoFilterConnectionField(
        TicketGQLType,
        str=graphene.String(),
    )
    ticket_attachments = OrderedDjangoFilterConnectionField(
        TicketAttachmentGQLType,
        orderBy=graphene.List(of_type=graphene.String),
    )

    ticket_details = OrderedDjangoFilterConnectionField(
        TicketGQLType,
        # showHistory=graphene.Boolean(),
        orderBy=graphene.List(of_type=graphene.String),
    )

    grievance_config = graphene.Field(GrievanceTypeConfigurationGQLType)
    grievance_location_scope = graphene.Field(GrievanceLocationScopeGQLType)
    grievance_locations = graphene.List(
        LocationGQLType,
        location_type=graphene.String(required=True),
        parent_id=graphene.Int(),
        search=graphene.String(),
    )

    comments = OrderedDjangoFilterConnectionField(
        CommentGQLType,
        orderBy=graphene.List(of_type=graphene.String),
    )

    grievance_types = OrderedDjangoFilterConnectionField(
        GrievanceTypeGQL,
        orderBy=graphene.List(of_type=graphene.String),
        category_id=graphene.ID(),
        description="Query all grievance types, optionally filter by category or active status",
    )

    grievance_categories = OrderedDjangoFilterConnectionField(
        GrievanceCategoryGQL,
        orderBy=graphene.List(of_type=graphene.String),
        description="Query all grievance categories, optionally filter by active status",
    )

    grievance_channels = OrderedDjangoFilterConnectionField(
        GrievanceChannelGQL,
        orderBy=graphene.List(of_type=graphene.String),
        description="Query all grievance channels, optionally filter by active status",
    )

    grievance_reports = graphene.List(
        GrievanceReportRowGQLType,
        report=graphene.String(required=True),
        date_from=graphene.Date(),
        date_to=graphene.Date(),
        agent_id=graphene.String(),
        paa_id=graphene.String(),
        paa_grievance_filter=graphene.String(),
        grievance_count=graphene.Int(),
        period=graphene.String(
            description="TREND report bucket: DAY, WEEK or MONTH (default)"
        ),
        reporter_kind=graphene.String(description="Reporter Type, e.g. legacygroup for PSSN I & II households"),
        description=(
            "Aggregated grievance reports with optional date, agent, PAA, "
            "and PAA grievance-count filters"
        ),
    )

    grievance_dashboard = graphene.List(
        GrievanceDashboardSectionGQLType,
        reports=graphene.List(graphene.String, required=True),
        date_from=graphene.Date(),
        date_to=graphene.Date(),
        agent_id=graphene.String(),
        paa_id=graphene.String(),
        paa_grievance_filter=graphene.String(),
        grievance_count=graphene.Int(),
        period=graphene.String(),
        reporter_kind=graphene.String(),
        description=(
            "Several grievance reports computed from one ticket load; "
            "accepts the same filters as grievanceReports"
        ),
    )

    grievance_household_complainants = graphene.List(
        HouseholdComplainantGQLType,
        benefit_plan_id=graphene.String(required=True),
        search=graphene.String(),
        description="Households of a household programme, searched by HHID or representative/head name",
    )

    grievance_legacy_household_complainants = graphene.List(
        LegacyHouseholdComplainantGQLType,
        search=graphene.String(),
        description="PSSN I & II households in the legacy registry, by household number, phone or head name",
    )

    def resolve_grievance_legacy_household_complainants(self, info, search=None, **kwargs):
        user = info.context.user
        if not any(user.has_perms(TicketConfig.permissions(p)) for p in (
                "gql_mutation_create_tickets_perms", "gql_mutation_update_tickets_perms")):
            raise PermissionDenied(_("grievance.unauthorized"))
        return search_legacy_households(user, search)

    def resolve_grievance_household_complainants(self, info, benefit_plan_id, search=None, **kwargs):
        user = info.context.user
        if not any(user.has_perms(TicketConfig.permissions(p)) for p in (
                "gql_mutation_create_tickets_perms", "gql_mutation_update_tickets_perms")):
            raise PermissionDenied(_("grievance.unauthorized"))
        return search_household_beneficiaries(info.context.user, benefit_plan_id, search)

    def resolve_comments(self, info, **kwargs):
        user = info.context.user

        if not user.has_perms(
            TicketConfig.permissions("gql_query_comments_perms")
        ):
            raise PermissionDenied(_("Unauthorized"))

        allowed_tickets = Ticket.get_queryset(Ticket.objects.all(), user)
        return gql_optimizer.query(
            Comment.objects.filter(ticket_id__in=allowed_tickets.values("id")),
            info,
        )

    def resolve_grievance_location_scope(self, info, **kwargs):
        _require_location_filter_access(info.context.user)
        return build_grievance_location_scope(info.context.user)

    def resolve_grievance_locations(
        self,
        info,
        location_type,
        parent_id=None,
        search=None,
        **kwargs,
    ):
        _require_location_filter_access(info.context.user)
        return grievance_locations_for_user(
            info.context.user,
            location_type,
            parent_id=parent_id,
            search=search,
        )

    def resolve_ticket_details(self, info, **kwargs):
        if not info.context.user.has_perms(
            TicketConfig.permissions("gql_query_tickets_perms")
        ):
            raise PermissionDenied(_("grievance.unauthorized"))
        queryset = Ticket.objects.filter(*append_validity_filter(**kwargs)).order_by(
            "title"
        )
        return gql_optimizer.query(
            annotate_ticket_metrics(Ticket.get_queryset(queryset, info.context.user)),
            info,
        )

    def resolve_tickets(self, info, **kwargs):
        """
        Extra steps to perform when Scheme is queried
        """
        # Check if user has permission
        if not info.context.user.has_perms(
            TicketConfig.permissions("gql_query_tickets_perms")
        ):
            raise PermissionDenied(_("grievance.unauthorized"))
        filters = []
        model = Ticket

        client_mutation_id = kwargs.get("client_mutation_id", None)
        if client_mutation_id:
            filters.append(
                Q(mutations__mutation__client_mutation_id=client_mutation_id)
            )

        location_id = next(
            (
                kwargs.get(field)
                for field in (
                    "village_id",
                    "ward_id",
                    "district_id",
                    "region_id",
                    "location_id",
                )
                if kwargs.get(field)
            ),
            None,
        )
        if location_id:
            filters.append(Q(event_location_id__in=location_subtree_ids(location_id)))

        reporter_kind = (kwargs.get("reporter_kind") or "").strip().lower()
        if reporter_kind:
            filters.append(reporter_kind_filter(reporter_kind))

        # Used to specify if user want to see all records including invalid records as history
        show_history = kwargs.get("show_history", False)
        ticket_version = kwargs.get("ticket_version", False)
        overdue = kwargs.get("overdue")
        if show_history or ticket_version:
            if ticket_version:
                filters.append(Q(version=ticket_version))
            history_query = model.history.filter(*filters).all()
            history_query = ticket_queryset_for_user(
                history_query,
                info.context.user,
            )
            history_query = annotate_ticket_metrics(history_query)
            if overdue is not None:
                history_query = history_query.filter(
                    _overdue_sort=1 if overdue else 0
                )
            query = history_query.as_instances()
        else:
            query = model.get_queryset(
                model.objects.filter(*filters, is_deleted=False).all(),
                info.context.user,
            )
            query = annotate_ticket_metrics(query)
            if overdue is not None:
                query = query.filter(_overdue_sort=1 if overdue else 0)

        return gql_optimizer.query(query, info)

    def resolve_ticketsStr(self, info, **kwargs):
        """
        Extra steps to perform when Scheme is queried
        """
        # Check if user has permission
        if not info.context.user.has_perms(
            TicketConfig.permissions("gql_query_tickets_perms")
        ):
            raise PermissionDenied(_("grievance.unauthorized"))
        filters = []

        # Used to specify if user want to see all records including invalid records as history
        show_history = kwargs.get("show_history", False)
        if not show_history:
            filters += append_validity_filter(**kwargs)

        client_mutation_id = kwargs.get("client_mutation_id", None)
        if client_mutation_id:
            filters.append(
                Q(mutations__mutation__client_mutation_id=client_mutation_id)
            )

        # str = kwargs.get('str')
        # if str is not None:
        #     filters += [Q(code__icontains=str) | Q(name__icontains=str)]

        query = Ticket.get_queryset(
            Ticket.objects.filter(*filters).all(),
            info.context.user,
        )
        return gql_optimizer.query(annotate_ticket_metrics(query), info)

    # def resolve_claim_attachments(self, info, **kwargs):
    #     if not info.context.user.has_perms(TicketConfig.gql_query_tickets_perms):
    #         raise PermissionDenied(_("unauthorized"))

    def resolve_grievance_config(self, info, **kwargs):
        user = info.context.user
        if not can_access_grievance_config(user):
            raise PermissionDenied(_("grievance.unauthorized"))
        return GrievanceTypeConfigurationGQLType()

    def resolve_grievance_types(self, info, category_id=None, is_active=None, **kwargs):
        user = info.context.user
        _require_setup_list_access(user, "types")
        qs = GrievanceType.objects.select_related("category").all()
        if category_id:
            _type, uuid = from_global_id(category_id)
            qs = qs.filter(category_id=uuid)
        if is_active is not None:
            qs = qs.filter(is_active=is_active)
        return qs

    def resolve_grievance_categories(self, info, is_active=None, **kwargs):
        user = info.context.user
        _require_setup_list_access(user, "categories")
        qs = GrievanceCategory.objects.all()
        if is_active is not None:
            qs = qs.filter(is_active=is_active)
        return qs

    def resolve_ticket_attachments(self, info, **kwargs):
        if not info.context.user.has_perms(
            TicketConfig.permissions("gql_query_tickets_perms")
        ):
            raise PermissionDenied(_("grievance.unauthorized"))
        from core.utils import filter_validity
        allowed_tickets = Ticket.get_queryset(
            Ticket.objects.all(),
            info.context.user,
        )
        qs = TicketAttachment.objects.filter(
            *filter_validity(),
            ticket_id__in=allowed_tickets.values("id"),
        )
        return gql_optimizer.query(qs, info)

    def resolve_grievance_channels(self, info, is_active=None, **kwargs):
        user = info.context.user
        _require_setup_list_access(user, "channels")
        qs = GrievanceChannel.objects.all()
        if is_active is not None:
            qs = qs.filter(is_active=is_active)
        return qs

    def resolve_grievance_reports(self, info, **kwargs):
        return resolve_grievance_report_rows(info, **kwargs)

    def resolve_grievance_dashboard(self, info, **kwargs):
        return resolve_grievance_dashboard_sections(info, **kwargs)


class Mutation(graphene.ObjectType):
    create_Ticket = CreateTicketMutation.Field()
    update_Ticket = UpdateTicketMutation.Field()
    delete_Ticket = DeleteTicketMutation.Field()

    create_comment = CreateCommentMutation.Field()

    resolve_grievance_by_comment = ResolveGrievanceByCommentMutation.Field()
    close_ticket = CloseTicketMutation.Field()
    resolve_ticket = ResolveTicketMutation.Field()
    send_back_ticket = SendBackTicketMutation.Field()
    escalate_ticket = EscalateTicketMutation.Field()
    reopen_ticket = ReopenTicketMutation.Field()

    create_grievance_category = CreateGrievanceCategoryMutation.Field()
    update_grievance_category = UpdateGrievanceCategoryMutation.Field()
    delete_grievance_category = DeleteGrievanceCategoryMutation.Field()

    create_grievance_type = CreateGrievanceTypeMutation.Field()
    update_grievance_type = UpdateGrievanceTypeMutation.Field()
    delete_grievance_type = DeleteGrievanceTypeMutation.Field()

    create_grievance_channel = CreateGrievanceChannelMutation.Field()
    update_grievance_channel = UpdateGrievanceChannelMutation.Field()
    delete_grievance_channel = DeleteGrievanceChannelMutation.Field()

    # create_ticket_attachment = CreateTicketAttachmentMutation.Field()
    # update_ticket_attachment = UpdateTicketAttachmentMutation.Field()


def on_bank_mutation(kwargs, k="uuid"):
    """
    This method is called on signal binding for scheme mutation
    """

    # get uuid from data
    ticket_uuid = kwargs["data"].get("uuid", None)
    if not ticket_uuid:
        return []
    # fetch the scheme object by uuid
    impacted_ticket = Ticket.objects.get(Q(uuid=ticket_uuid))
    # Create a mutation object
    TicketMutation.objects.create(
        Bank=impacted_ticket, mutation_id=kwargs["mutation_log_id"]
    )
    return []


def on_ticket_mutation(**kwargs):
    uuids = kwargs["data"].get("uuids", [])
    if not uuids:
        uuid = kwargs["data"].get("claim_uuid", None)
        uuids = [uuid] if uuid else []
    if not uuids:
        return []
    impacted_tickets = Ticket.objects.filter(uuid__in=uuids).all()
    for ticket in impacted_tickets:
        TicketMutation.objects.create(
            Ticket=ticket, mutation_id=kwargs["mutation_log_id"]
        )
    return []


def bind_signals():
    signal_mutation_module_validate[MODULE_NAME].connect(on_ticket_mutation)
