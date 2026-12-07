import core
from django.apps import apps
from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models
from graphql import ResolveInfo
from core import models as core_models
from core.models import HistoryBusinessModel, User, HistoryModel
from grievance_social_protection.codes import PREFIXES, missing_code, next_code


def check_if_user_or_individual(generic_field):
    individual = apps.get_model("individual", "Individual")
    beneficiary = apps.get_model("social_protection", "Beneficiary")
    household = apps.get_model("social_protection", "GroupBeneficiary")
    allowed = [User, individual, beneficiary, household]
    if apps.is_installed("legacy_individual"):
        allowed.append(apps.get_model("legacy_individual", "LegacyGroup"))
    if not isinstance(generic_field, tuple(allowed)):
        raise ValueError(
            "Reporter must be a User, a Beneficiary, a Household, an Individual or a legacy household."
        )


class Ticket(HistoryBusinessModel):
    class TicketStatus(models.TextChoices):
        # TMP FOR NOW
        RECEIVED = "RECEIVED", "Received"
        OPEN = "OPEN", "Open"
        IN_PROGRESS = "IN_PROGRESS", "In Progress"
        RESOLVED = "RESOLVED", "Resolved"
        CLOSED = "CLOSED", "Closed"

    key = models.TextField(null=True, blank=True)
    title = models.CharField(max_length=255, blank=True, null=True)
    description = models.TextField(blank=True, null=True)
    code = models.CharField(max_length=16, unique=True, blank=True, null=True)

    reporter_type = models.ForeignKey(
        ContentType, on_delete=models.DO_NOTHING, null=True, blank=True
    )
    reporter_id = models.CharField(max_length=255, null=True, blank=True)
    reporter = GenericForeignKey("reporter_type", "reporter_id")

    attending_staff = models.ForeignKey(User, models.DO_NOTHING, blank=True, null=True)
    date_of_incident = models.DateField(blank=True, null=True)
    status = models.CharField(
        max_length=20,
        blank=False,
        null=False,
        choices=TicketStatus.choices,
        default=TicketStatus.RECEIVED,
    )
    priority = models.CharField(max_length=20, blank=True, null=True)
    due_date = models.DateField(blank=True, null=True)
    # 0: with the district (not escalated), 1: escalated to the region, 2: escalated to TASAF HQ.
    # Each escalation is recorded in json_ext["escalations"] (escalation.py).
    escalation_level = models.SmallIntegerField(default=0)
    escalated_at = models.DateTimeField(blank=True, null=True)

    category = models.CharField(max_length=255, blank=True, null=True)
    flags = models.CharField(max_length=255, blank=True, null=True)
    channel = models.CharField(max_length=255, blank=True, null=True)
    resolution = models.CharField(max_length=255, blank=True, null=True)
    consent_given = models.BooleanField(default=False)
    event_location = models.ForeignKey(
        "location.Location",
        models.DO_NOTHING,
        db_column="EventLocationId",
        related_name="grievance_tickets",
        blank=True,
        null=True,
    )
    external_reporter_first_name = models.CharField(
        max_length=255,
        blank=True,
        null=True,
    )
    external_reporter_last_name = models.CharField(
        max_length=255,
        blank=True,
        null=True,
    )
    external_reporter_phone = models.CharField(
        max_length=50,
        blank=True,
        null=True,
    )
    external_reporter_email = models.EmailField(
        max_length=254,
        blank=True,
        null=True,
    )
    external_reporter_location = models.ForeignKey(
        "location.Location",
        models.DO_NOTHING,
        db_column="ExternalReporterLocationId",
        related_name="external_reporter_grievance_tickets",
        blank=True,
        null=True,
    )

    def clean(self):
        super().clean()
        if self.reporter:
            check_if_user_or_individual(self.reporter)

    def __str__(self):
        return f"{self.title}"

    @classmethod
    def filter_queryset(cls, queryset=None):
        if queryset is None:
            queryset = cls.objects.all()
        queryset = queryset.filter(date_valid_to__isnull=True)
        return queryset

    @classmethod
    def get_queryset(cls, queryset, user):
        from .location_scope import ticket_queryset_for_user

        queryset = cls.filter_queryset(queryset)
        if isinstance(user, ResolveInfo):
            user = user.context.user
        if settings.ROW_SECURITY and user.is_anonymous:
            return queryset.filter(id=None)
        return ticket_queryset_for_user(queryset, user)


class TicketMutation(core_models.UUIDModel, core_models.ObjectMutation):
    ticket = models.ForeignKey(Ticket, models.DO_NOTHING, related_name="mutations")
    mutation = models.ForeignKey(
        core_models.MutationLog, models.DO_NOTHING, related_name="tickets"
    )

    class Meta:
        managed = True
        db_table = "ticket_TicketMutation"


class TicketAttachment(
    core_models.UUIDModel,
    core_models.UUIDVersionedModel,
):
    ticket = models.ForeignKey(
        Ticket,
        models.DO_NOTHING,
        related_name="attachment",
        db_column="TicketId",
        blank=True,
        null=True,
    )
    filename = models.TextField(max_length=1000, blank=True, null=True)
    mime_type = models.TextField(max_length=255, blank=True, null=True)
    url = models.TextField(max_length=1000, blank=True, null=True)
    document = models.TextField(blank=True, null=True)
    # date = fields.DateField(blank=True, default=py_datetime.now)

    def __str__(self):
        return f"{self.filename}"

    # def full_file_path(self):
    #     if not TicketConfig.tickets_attachments_root_path or not self.filename:
    #         return None
    #     return os.path.join(TicketConfig.tickets_attachments_root_path, self.filename)

    class Meta:
        managed = True
        db_table = "tblTicketAttachment"

    @classmethod
    def filter_queryset(cls, queryset=None):
        if queryset is None:
            queryset = cls.objects.all()
        queryset = queryset.filter(*core.filter_validity())
        return queryset

    @classmethod
    def get_queryset(cls, queryset, user):
        queryset = cls.filter_queryset(queryset)
        if isinstance(user, ResolveInfo):
            user = user.context.user
        if settings.ROW_SECURITY and user.is_anonymous:
            return queryset.filter(id=None)
        if settings.ROW_SECURITY:
            pass
        return queryset


class AttachmentMutation(core_models.UUIDModel, core_models.ObjectMutation):
    ticket = models.ForeignKey(
        TicketAttachment, models.DO_NOTHING, related_name="mutations"
    )
    mutation = models.ForeignKey(
        core_models.MutationLog, models.DO_NOTHING, related_name="attachment"
    )

    class Meta:
        managed = True
        db_table = "ticket_AttachmentMutation"


class Comment(HistoryModel):
    ticket = models.ForeignKey(
        Ticket, on_delete=models.DO_NOTHING, null=False, blank=False
    )
    commenter_type = models.ForeignKey(
        ContentType, on_delete=models.DO_NOTHING, null=True, blank=True
    )
    commenter_id = models.CharField(max_length=255, null=True, blank=True)
    commenter = GenericForeignKey("commenter_type", "commenter_id")
    comment = models.TextField(blank=False, null=False)
    is_resolution = models.BooleanField(blank=False, null=False, default=False)

    def clean(self):
        super().clean()
        if self.commenter:
            check_if_user_or_individual(self.commenter)

        if self.is_resolution:
            existing_resolved_comments = Comment.objects.filter(
                ticket=self.ticket, is_resolution=True
            )

            if self.id:
                existing_resolved_comments = existing_resolved_comments.exclude(
                    id=self.id
                )

            if existing_resolved_comments.exists():
                raise ValueError(
                    "Another comment for this ticket is already marked as resolved."
                )


class GrievanceCategory(core_models.UUIDModel, HistoryBusinessModel):
    code = models.CharField(max_length=50, null=True, blank=True)
    name = models.CharField(max_length=255)
    timeline = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "grievance_GrievanceCategory"

    def save(self, *args, **kwargs):
        # the backend gives the code on first save; people never type it
        if missing_code(self.code):
            self.code = next_code(type(self), PREFIXES[type(self).__name__])
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class GrievanceType(core_models.UUIDModel, HistoryBusinessModel):
    code = models.CharField(max_length=50, unique=True, null=True, blank=True)
    name = models.CharField(max_length=255)
    is_active = models.BooleanField(default=True)
    category = models.ForeignKey(
        GrievanceCategory,
        on_delete=models.DO_NOTHING,
        related_name="types",
        null=True,
        blank=True,
    )

    class Meta:
        db_table = "grievance_GrievanceType"
        unique_together = ("category", "name")

    def save(self, *args, **kwargs):
        # the backend gives the code on first save; people never type it
        if missing_code(self.code):
            self.code = next_code(type(self), PREFIXES[type(self).__name__])
        return super().save(*args, **kwargs)

    def __str__(self):
        if self.category:
            return f"{self.category.name} - {self.name}"
        return self.name


class GrievanceChannel(core_models.UUIDModel, HistoryBusinessModel):
    code = models.CharField(max_length=50, null=True, blank=True)
    name = models.CharField(max_length=255, unique=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "grievance_GrievanceChannel"

    def save(self, *args, **kwargs):
        # the backend gives the code on first save; people never type it
        if missing_code(self.code):
            self.code = next_code(type(self), PREFIXES[type(self).__name__])
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.name
