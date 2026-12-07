from datetime import date, datetime, timedelta, timezone as dt_timezone
from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import SimpleTestCase

from core.gql.gql_mutations.base_mutation import BaseMutation
from grievance_social_protection import escalation, gql_mutations
from grievance_social_protection.apps import TicketConfig
from grievance_social_protection.gql_mutations import EscalateTicketMutation
from grievance_social_protection.gql_queries import _legacy_status_bucket
from grievance_social_protection.models import Ticket

S = Ticket.TicketStatus
TICKET_ID = "00000000-0000-0000-0000-000000000000"
TODAY = date(2026, 12, 7)


class UserWithRights:
    is_authenticated = True

    def __init__(self, *rights):
        self.id = None
        self.username = "tester"
        self.rights = {int(right) for right in rights}

    def has_perms(self, permissions):
        return all(int(permission) in self.rights for permission in permissions)


def ticket(status=S.IN_PROGRESS, level=0, deadline=None, escalated_at=None, handler_id=None, json_ext=None):
    item = Ticket(id=TICKET_ID, code="GRS1", status=status, escalation_level=level, escalated_at=escalated_at,
                  json_ext=json_ext or {})
    item.attending_staff_id = handler_id
    item._expected_resolution_date = deadline
    return item


class EscalateTestCase(SimpleTestCase):
    def test_only_unresolved_grievances_below_hq_escalate(self):
        for status in (S.RECEIVED, S.OPEN, S.IN_PROGRESS):
            with self.subTest(status=status):
                self.assertEqual(escalation.require_escalatable(ticket(status)), escalation.REGION)
        self.assertEqual(escalation.require_escalatable(ticket(level=1)), escalation.HQ)
        for status in (S.RESOLVED, S.CLOSED):
            with self.subTest(status=status), self.assertRaises(ValidationError):
                escalation.require_escalatable(ticket(status))
        with self.assertRaises(ValidationError):
            escalation.require_escalatable(ticket(level=2))

    def test_escalate_moves_up_one_level_and_records_it(self):
        item = ticket(json_ext={"other": 1})
        now = datetime(2026, 12, 7, 6, 0, tzinfo=dt_timezone.utc)
        escalation.escalate(item, by=SimpleNamespace(username="sup"), reason=" stuck ", automatic=False, now=now)
        self.assertEqual((item.escalation_level, item.escalated_at, item.status), (1, now, S.IN_PROGRESS))
        escalation.escalate(item, by=None, reason="late", automatic=True, now=now)
        self.assertEqual(item.escalation_level, 2)
        self.assertEqual(item.json_ext["other"], 1)
        self.assertEqual(
            [(e["level"], e["by"], e["automatic"], e["reason"]) for e in item.json_ext["escalations"]],
            [(1, "sup", False, "stuck"), (2, None, True, "late")],
        )


class DailyRunTestCase(SimpleTestCase):
    def test_past_the_deadline_goes_to_the_region(self):
        due = list(escalation.due_for_escalation([
            ticket(deadline=TODAY - timedelta(days=1)),
            ticket(deadline=TODAY),  # due today: not yet
            ticket(deadline=None),  # no deadline: never
        ], TODAY))
        self.assertEqual(len(due), 1)
        self.assertIn("deadline", due[0][1])

    def test_after_its_days_at_the_region_it_goes_to_hq(self):
        days = TicketConfig.escalation_days_at_region
        at = lambda d: datetime.combine(TODAY - timedelta(days=d), datetime.min.time(), tzinfo=dt_timezone.utc)
        due = list(escalation.due_for_escalation([
            ticket(level=1, escalated_at=at(days + 1), deadline=TODAY - timedelta(days=30)),
            ticket(level=1, escalated_at=at(days), deadline=TODAY - timedelta(days=30)),
            ticket(level=2, escalated_at=at(60), deadline=TODAY - timedelta(days=90)),  # the last level
        ], TODAY))
        self.assertEqual(len(due), 1)
        self.assertEqual(due[0][0].escalated_at, at(days + 1))

    def test_handler_is_warned_once_before_the_deadline(self):
        days = TicketConfig.escalation_warning_days
        soon = TODAY + timedelta(days=days)
        warned = list(escalation.due_for_warning([
            ticket(deadline=soon, handler_id="h"),
            ticket(deadline=TODAY, handler_id="h"),
            ticket(deadline=soon + timedelta(days=1), handler_id="h"),  # not yet
            ticket(deadline=soon, handler_id=None),  # nobody to warn
            ticket(deadline=soon, handler_id="h", json_ext={"deadline_warning_for": soon.isoformat()}),
            ticket(deadline=soon, handler_id="h", level=1),  # already escalated
        ], TODAY))
        self.assertEqual([deadline for _, deadline in warned], [soon, TODAY])


class EscalateMutationTestCase(SimpleTestCase):
    def _escalate(self, user, stored, **data):
        info = SimpleNamespace(context=SimpleNamespace(user=user))
        with patch.object(gql_mutations, "_require_ticket_access", return_value=stored), \
                patch.object(BaseMutation, "mutate_and_get_payload", return_value="escalated"):
            return EscalateTicketMutation.mutate_and_get_payload(None, info, id=TICKET_ID, **data)

    def test_needs_the_escalate_right(self):
        with self.assertRaises(PermissionDenied):
            self._escalate(UserWithRights(127000, 127002, 127008), ticket(), reason="stuck")
        self.assertEqual(self._escalate(UserWithRights(127000, 127012), ticket(), reason="stuck"), "escalated")

    def test_needs_a_reason_and_an_escalatable_grievance(self):
        user = UserWithRights(127000, 127012)
        with self.assertRaises(ValidationError):
            self._escalate(user, ticket(), reason="  ")
        with self.assertRaises(ValidationError):
            self._escalate(user, ticket(S.RESOLVED), reason="stuck")
        with self.assertRaises(ValidationError):
            self._escalate(user, ticket(level=2), reason="stuck")


class ReportTestCase(SimpleTestCase):
    def test_an_unresolved_escalated_grievance_counts_as_escalated(self):
        self.assertEqual(_legacy_status_bucket(ticket(level=1)), "escalated")
        self.assertEqual(_legacy_status_bucket(ticket(S.CLOSED, level=2)), "closed")
        self.assertEqual(_legacy_status_bucket(ticket(level=0)), "in_progress")
