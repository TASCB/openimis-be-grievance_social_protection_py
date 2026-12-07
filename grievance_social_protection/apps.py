import logging

from django.apps import AppConfig

logger = logging.getLogger(__name__)

MODULE_NAME = "grievance_social_protection"

DEFAULT_STRING = "Default"
# CRON timedelta: {days},{hours}
DEFAULT_TIME_RESOLUTION = "5,0"

DEFAULT_CFG = {
    "default_validations_disabled": False,
    "gql_query_tickets_perms": ["127000"],
    "gql_query_comments_perms": ["127004"],
    "gql_mutation_create_tickets_perms": ["127001"],
    "gql_mutation_update_tickets_perms": ["127002"],
    "gql_mutation_delete_tickets_perms": ["127003"],
    "gql_mutation_create_comment_perms": ["127005"],
    "gql_mutation_resolve_grievance_perms": ["127006"],
    # Sensitive tickets (matching priority or flag) also need this to be resolved/closed, and their
    # attending staff can never close them (independent checker).
    "gql_mutation_approve_sensitive_closure_perms": ["127007"],
    # Split out of the update right (127002), so a supervisor's actions can be told apart from editing:
    # choosing or changing a grievance's handler and reopening a closed one.
    "gql_mutation_assign_tickets_perms": ["127008"],
    "gql_mutation_reopen_tickets_perms": ["127009"],
    # The setup lists, one right per list and action. "View" opens the list's own page; the lists'
    # entries stay readable to anyone who can view grievances, because filing picks from them.
    "gql_query_grievance_categories_perms": ["127100"],
    "gql_mutation_create_grievance_categories_perms": ["127101"],
    "gql_mutation_update_grievance_categories_perms": ["127102"],
    "gql_mutation_delete_grievance_categories_perms": ["127103"],
    "gql_query_grievance_types_perms": ["127110"],
    "gql_mutation_create_grievance_types_perms": ["127111"],
    "gql_mutation_update_grievance_types_perms": ["127112"],
    "gql_mutation_delete_grievance_types_perms": ["127113"],
    "gql_query_grievance_channels_perms": ["127120"],
    "gql_mutation_create_grievance_channels_perms": ["127121"],
    "gql_mutation_update_grievance_channels_perms": ["127122"],
    "gql_mutation_delete_grievance_channels_perms": ["127123"],
    # Reports, one right per report, and the dashboard. A report counts only grievances in the user's
    # locations; the dashboard shows only the charts whose reports the user may see.
    "gql_query_grievance_dashboard_perms": ["127200"],
    "gql_query_grievance_report_summary_perms": ["127201"],
    "gql_query_grievance_report_trend_perms": ["127202"],
    "gql_query_grievance_report_category_perms": ["127203"],
    "gql_query_grievance_report_channel_perms": ["127204"],
    "gql_query_grievance_report_resolution_status_perms": ["127205"],
    "gql_query_grievance_report_status_by_type_perms": ["127206"],
    "gql_query_grievance_report_status_by_category_perms": ["127207"],
    "gql_query_grievance_report_status_by_channel_perms": ["127208"],
    "gql_query_grievance_report_status_by_paa_perms": ["127209"],
    "gql_query_grievance_report_paa_summary_perms": ["127210"],
    "gql_query_grievance_report_paa_without_grievances_perms": ["127211"],
    "gql_query_grievance_report_closure_timeline_perms": ["127212"],
    "gql_query_grievance_report_closure_timeline_by_paa_perms": ["127213"],
    "gql_query_grievance_report_overdue_by_paa_perms": ["127214"],
    "gql_query_grievance_report_custom_perms": ["127215"],
    # Confirm and close: closing a grievance (after Resolve, or directly) and sending a resolution back
    # to In progress. Resolving stays with 127006 (gql_mutation_resolve_grievance_perms).
    "gql_mutation_close_tickets_perms": ["127011"],
    # Escalation (escalation.py): a grievance not resolved in time moves up from the district to the region,
    # then to TASAF HQ. Escalating by hand needs 127012 (migration 0036 gives it to roles that can assign).
    # Owners of each level are the users with that level's right whose locations cover the grievance;
    # no role holds them yet: who handles escalations is still to be agreed.
    "gql_mutation_escalate_tickets_perms": ["127012"],
    "grievance_escalation_region_perms": ["127013"],
    "grievance_escalation_hq_perms": ["127014"],
    # Days a grievance may stay with the region before the daily job sends it on to HQ.
    "escalation_days_at_region": 7,
    # The daily job warns the handler this many days before the deadline (0: no warning).
    "escalation_warning_days": 2,
    # Whose name the daily job's changes are recorded under.
    "escalation_system_username": "Admin",
    # What a resolution came to, code -> label; recorded with each Resolve.
    "resolution_outcomes": {
        "RESOLVED_IN_FAVOUR": "Resolved in the complainant's favour",
        "NOT_SUBSTANTIATED": "Not substantiated",
        "REFERRED": "Referred elsewhere",
    },
    "sensitive_closure_priorities": ["Critical", "High"],
    "sensitive_closure_flags": [],
    "tickets_attachments_root_path": None,
    "grievance_types": [DEFAULT_STRING, "Category A", "Category B"],
    "grievance_flags": [DEFAULT_STRING, "Flag A", "Flag B"],
    "grievance_channels": ["Web", "USSD", "Mobile App", "Call Center"],
    # Default channels: always present (migration 0034), never edited or deleted (channel_rules.py).
    "protected_grievance_channels": ["Web", "Mobile App", "USSD"],
    "default_responses": {DEFAULT_STRING: DEFAULT_STRING},
    "grievance_anonymized_fields": {DEFAULT_STRING: []},
    # CRON timedelta: {days},{hours}
    "resolution_times": DEFAULT_TIME_RESOLUTION,
    "default_resolution": {
        DEFAULT_STRING: DEFAULT_TIME_RESOLUTION,
        "Category A": "4,0",
        "Category B": "6,12",
    },
    "attending_staff_role_ids": [],
    "default_attending_staff_role_ids": {DEFAULT_STRING: [1, 2]},
}


# Each report's right is its own config key, so the Roles page lists it (core collects keys ending in _perms).
REPORT_PERMISSION_FIELDS = {
    "SUMMARY": "gql_query_grievance_report_summary_perms",
    "TREND": "gql_query_grievance_report_trend_perms",
    "CATEGORY": "gql_query_grievance_report_category_perms",
    "CHANNEL": "gql_query_grievance_report_channel_perms",
    "RESOLUTION_STATUS": "gql_query_grievance_report_resolution_status_perms",
    "STATUS_BY_TYPE": "gql_query_grievance_report_status_by_type_perms",
    "STATUS_BY_CATEGORY": "gql_query_grievance_report_status_by_category_perms",
    "STATUS_BY_CHANNEL": "gql_query_grievance_report_status_by_channel_perms",
    "STATUS_BY_PAA": "gql_query_grievance_report_status_by_paa_perms",
    "PAA_SUMMARY": "gql_query_grievance_report_paa_summary_perms",
    "PAA_WITHOUT_GRIEVANCES": "gql_query_grievance_report_paa_without_grievances_perms",
    "CLOSURE_TIMELINE": "gql_query_grievance_report_closure_timeline_perms",
    "CLOSURE_TIMELINE_BY_PAA": "gql_query_grievance_report_closure_timeline_by_paa_perms",
    "OVERDUE_BY_PAA": "gql_query_grievance_report_overdue_by_paa_perms",
    "CUSTOM": "gql_query_grievance_report_custom_perms",
}


class TicketConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = MODULE_NAME
    gql_query_tickets_perms = []
    gql_query_comments_perms = []
    gql_mutation_create_tickets_perms = []
    gql_mutation_update_tickets_perms = []
    gql_mutation_delete_tickets_perms = []
    gql_mutation_resolve_grievance_perms = []
    gql_mutation_create_comment_perms = []
    gql_mutation_approve_sensitive_closure_perms = []
    gql_mutation_assign_tickets_perms = []
    gql_mutation_reopen_tickets_perms = []
    gql_mutation_close_tickets_perms = []
    gql_mutation_escalate_tickets_perms = []
    grievance_escalation_region_perms = []
    grievance_escalation_hq_perms = []
    escalation_days_at_region = 7
    escalation_warning_days = 2
    escalation_system_username = "Admin"
    resolution_outcomes = {}
    gql_query_grievance_dashboard_perms = []
    gql_query_grievance_report_summary_perms = []
    gql_query_grievance_report_trend_perms = []
    gql_query_grievance_report_category_perms = []
    gql_query_grievance_report_channel_perms = []
    gql_query_grievance_report_resolution_status_perms = []
    gql_query_grievance_report_status_by_type_perms = []
    gql_query_grievance_report_status_by_category_perms = []
    gql_query_grievance_report_status_by_channel_perms = []
    gql_query_grievance_report_status_by_paa_perms = []
    gql_query_grievance_report_paa_summary_perms = []
    gql_query_grievance_report_paa_without_grievances_perms = []
    gql_query_grievance_report_closure_timeline_perms = []
    gql_query_grievance_report_closure_timeline_by_paa_perms = []
    gql_query_grievance_report_overdue_by_paa_perms = []
    gql_query_grievance_report_custom_perms = []
    gql_query_grievance_categories_perms = []
    gql_mutation_create_grievance_categories_perms = []
    gql_mutation_update_grievance_categories_perms = []
    gql_mutation_delete_grievance_categories_perms = []
    gql_query_grievance_types_perms = []
    gql_mutation_create_grievance_types_perms = []
    gql_mutation_update_grievance_types_perms = []
    gql_mutation_delete_grievance_types_perms = []
    gql_query_grievance_channels_perms = []
    gql_mutation_create_grievance_channels_perms = []
    gql_mutation_update_grievance_channels_perms = []
    gql_mutation_delete_grievance_channels_perms = []
    sensitive_closure_priorities = DEFAULT_CFG["sensitive_closure_priorities"]
    sensitive_closure_flags = DEFAULT_CFG["sensitive_closure_flags"]
    tickets_attachments_root_path = None

    grievance_types = []
    grievance_flags = []
    grievance_channels = []
    protected_grievance_channels = DEFAULT_CFG["protected_grievance_channels"]
    default_responses = {}
    grievance_anonymized_fields = {}
    resolution_times = {}
    default_resolution = {}
    attending_staff_role_ids = []
    default_attending_staff_role_ids = {}

    @classmethod
    def permissions(cls, field):
        return getattr(cls, field, None) or DEFAULT_CFG[field]

    @classmethod
    def report_permissions(cls, report):
        """The rights that open one report; None for a report that has none, which nobody may open."""
        field = REPORT_PERMISSION_FIELDS.get(report)
        return cls.permissions(field) if field else None

    def ready(self):
        from core.models import ModuleConfiguration

        cfg = ModuleConfiguration.get_or_default(MODULE_NAME, DEFAULT_CFG)
        self.__validate_grievance_dict_fields(cfg, "default_responses")
        self.__validate_grievance_dict_fields(cfg, "grievance_anonymized_fields")
        self.__validate_grievance_dict_fields(cfg, "default_resolution")
        self.__validate_grievance_default_resolution_time(cfg)
        self.__load_config(cfg)

    @classmethod
    def __validate_grievance_dict_fields(cls, cfg, field_name):
        def get_grievance_type_options_msg(types):
            types_string = ", ".join(types)
            return logger.info(f"Available grievance types: {types_string}")

        dict_field = cfg.get(field_name, {})
        if not dict_field:
            return

        grievance_types = cfg.get("grievance_types", [])
        if not grievance_types:
            logger.warning(
                "Please specify grievance_types if you want to setup %s.", field_name
            )

        if not isinstance(dict_field, dict):
            get_grievance_type_options_msg(grievance_types)
            return

        for field_key in dict_field.keys():
            if field_key not in grievance_types:
                logger.warning("%s in %s not in grievance_types", field_key, field_name)
                get_grievance_type_options_msg(grievance_types)

    @classmethod
    def __validate_grievance_default_resolution_time(cls, cfg):
        dict_field = cfg.get("default_resolution", {})
        if not dict_field:
            return
        for key in dict_field:
            value = dict_field[key]
            if value in ["", None]:
                resolution_times = cfg.get("resolution_times", DEFAULT_TIME_RESOLUTION)
                logger.warning(
                    '"%s" has no value for resolution. The default one is taken as "%s".',
                    key,
                    resolution_times,
                )
                dict_field[key] = resolution_times
            else:
                if "," not in value:
                    logger.warning(
                        "Invalid input. Configuration should contain two integers "
                        "representing days and hours, separated by a comma."
                    )
                else:
                    parts = value.split(",")
                    # Parse days and hours
                    days = int(parts[0])
                    hours = int(parts[1])
                    # Validate days and hours
                    if 0 <= days < 99 and 0 <= hours < 24:
                        logger.info(f"Days: {days}, Hours: {hours}")
                    else:
                        logger.warning(
                            "Invalid input. Days must be between 0 and 99, "
                            "and hours must be between 0 and 24."
                        )

    @classmethod
    def __load_config(cls, cfg):
        """
        Load all config fields that match current AppConfig class fields, all custom fields have to be loaded separately
        """
        for field in cfg:
            if hasattr(TicketConfig, field):
                setattr(TicketConfig, field, cfg[field])


def resolution_outcomes():
    """The configured resolution outcomes, code -> label."""
    return TicketConfig.resolution_outcomes or DEFAULT_CFG["resolution_outcomes"]
