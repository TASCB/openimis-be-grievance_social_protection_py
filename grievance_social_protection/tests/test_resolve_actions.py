from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import SimpleTestCase

from core.gql.gql_mutations.base_mutation import BaseMutation
from grievance_social_protection import gql_mutations
from grievance_social_protection.apps import DEFAULT_CFG, TicketConfig
from grievance_social_protection.gql_mutations import (
    CloseTicketMutation,
    ResolveGrievanceByCommentMutation,
    ResolveTicketMutation,
    SendBackTicketMutation,
    UpdateTicketMutation,
)
from grievance_social_protection.models import Ticket

S = Ticket.TicketStatus
TICKET_ID = "00000000-0000-0000-0000-000000000000"
VIEW, EDIT, RESOLVE, APPROVE, CLOSE = 127000, 127002, 127006, 127007, 127011


class UserWithRights:
    is_authenticated = True

    def __init__(self, *rights, id=None, username="tester"):
        self.id = id
        self.username = username
        self.rights = {int(right) for right in rights}

    def has_perms(self, permissions):
        return all(int(permission) in self.rights for permission in permissions)


def stored(status, priority="Low", attending_staff_id=None, resolved_by=None):
    json_ext = {"resolution": {"resolved_by": resolved_by}} if resolved_by else {}
    return SimpleNamespace(
        id=TICKET_ID, status=status, priority=priority, flags=None,
        attending_staff_id=attending_staff_id, json_ext=json_ext,
    )


def run(mutation, user, ticket, **data):
    info = SimpleNamespace(context=SimpleNamespace(user=user))
    with patch.object(gql_mutations, "_require_ticket_access", return_value=ticket), \
            patch.object(BaseMutation, "mutate_and_get_payload", return_value="authorized"):
        return mutation.mutate_and_get_payload(None, info, id=TICKET_ID, **data)


class CloseRightTestCase(SimpleTestCase):
    def test_close_right_is_listed_for_the_roles_page(self):
        self.assertEqual(DEFAULT_CFG["gql_mutation_close_tickets_perms"], [str(CLOSE)])

    def test_resolve_right_alone_no_longer_closes(self):
        with self.assertRaises(PermissionDenied):
            run(CloseTicketMutation, UserWithRights(VIEW, EDIT, RESOLVE), stored(S.RESOLVED), comment="Confirmed")

    def test_close_right_confirms_a_resolved_grievance(self):
        self.assertEqual(
            run(CloseTicketMutation, UserWithRights(VIEW, CLOSE), stored(S.RESOLVED), comment="Confirmed"),
            "authorized")

    def test_direct_close_from_in_progress_needs_both_rights(self):
        with self.assertRaises(PermissionDenied):
            run(CloseTicketMutation, UserWithRights(VIEW, CLOSE), stored(S.IN_PROGRESS), comment="Done")
        self.assertEqual(
            run(CloseTicketMutation, UserWithRights(VIEW, RESOLVE, CLOSE), stored(S.IN_PROGRESS), comment="Done"),
            "authorized")

    def test_resolve_by_comment_needs_both_rights(self):
        comment = SimpleNamespace(ticket=stored(S.RESOLVED))
        info = lambda user: SimpleNamespace(context=SimpleNamespace(user=user))  # noqa: E731
        with patch.object(gql_mutations.Comment.objects, "filter") as found, \
                patch.object(gql_mutations, "ensure_ticket_access"), \
                patch.object(BaseMutation, "mutate_and_get_payload", return_value="authorized"):
            found.return_value.select_related.return_value.first.return_value = comment
            with self.assertRaises(PermissionDenied):
                ResolveGrievanceByCommentMutation.mutate_and_get_payload(None, info(UserWithRights(RESOLVE)), id="c")
            self.assertEqual(
                ResolveGrievanceByCommentMutation.mutate_and_get_payload(
                    None, info(UserWithRights(RESOLVE, CLOSE)), id="c"),
                "authorized")


class ResolveTestCase(SimpleTestCase):
    def test_resolve_needs_the_resolve_right(self):
        with self.assertRaises(PermissionDenied):
            run(ResolveTicketMutation, UserWithRights(VIEW, EDIT, CLOSE), stored(S.IN_PROGRESS),
                comment="Paid", outcome="RESOLVED_IN_FAVOUR")
        self.assertEqual(
            run(ResolveTicketMutation, UserWithRights(VIEW, RESOLVE), stored(S.IN_PROGRESS),
                comment="Paid", outcome="RESOLVED_IN_FAVOUR"),
            "authorized")

    def test_only_a_grievance_in_progress_can_be_resolved(self):
        for status in (S.RECEIVED, S.OPEN, S.RESOLVED, S.CLOSED):
            with self.subTest(status=status), self.assertRaises(ValidationError):
                run(ResolveTicketMutation, UserWithRights(VIEW, RESOLVE), stored(status),
                    comment="Paid", outcome="RESOLVED_IN_FAVOUR")

    def test_a_sensitive_grievance_is_resolved_by_its_handler(self):
        handler = UserWithRights(VIEW, RESOLVE, id=7)
        self.assertEqual(
            run(ResolveTicketMutation, handler, stored(S.IN_PROGRESS, priority="Critical", attending_staff_id=7),
                comment="Referred", outcome="REFERRED"),
            "authorized")

    def test_outcomes_come_from_config(self):
        from grievance_social_protection.apps import resolution_outcomes

        self.assertIn("NOT_SUBSTANTIATED", resolution_outcomes())
        with patch.object(TicketConfig, "resolution_outcomes", {"FIXED": "Fixed"}):
            self.assertEqual(resolution_outcomes(), {"FIXED": "Fixed"})


@patch.object(TicketConfig, "sensitive_closure_priorities", ["Critical", "High"])
class SensitiveConfirmTestCase(SimpleTestCase):
    def test_whoever_resolved_a_sensitive_grievance_cannot_close_it(self):
        approver = UserWithRights(VIEW, CLOSE, APPROVE, id=9, username="approver")
        with self.assertRaises(PermissionDenied):
            run(CloseTicketMutation, approver, stored(S.RESOLVED, "Critical", resolved_by="approver"),
                comment="Confirmed")
        self.assertEqual(
            run(CloseTicketMutation, approver, stored(S.RESOLVED, "Critical", resolved_by="officer"),
                comment="Confirmed"),
            "authorized")

    def test_closing_a_sensitive_grievance_still_needs_approval(self):
        with self.assertRaises(PermissionDenied):
            run(CloseTicketMutation, UserWithRights(VIEW, CLOSE), stored(S.RESOLVED, "High", resolved_by="officer"),
                comment="Confirmed")


class SendBackTestCase(SimpleTestCase):
    def test_send_back_needs_the_close_right(self):
        with self.assertRaises(PermissionDenied):
            run(SendBackTicketMutation, UserWithRights(VIEW, EDIT, RESOLVE), stored(S.RESOLVED), reason="Not paid")
        self.assertEqual(
            run(SendBackTicketMutation, UserWithRights(VIEW, CLOSE), stored(S.RESOLVED), reason="Not paid"),
            "authorized")

    def test_only_a_resolved_grievance_can_be_sent_back(self):
        for status in (S.RECEIVED, S.IN_PROGRESS, S.CLOSED):
            with self.subTest(status=status), self.assertRaises(ValidationError):
                run(SendBackTicketMutation, UserWithRights(VIEW, CLOSE), stored(status), reason="Not paid")


class EditStatusTestCase(SimpleTestCase):
    def _edit(self, status_now, new_status):
        with patch.object(gql_mutations, "_require_ticket_access", return_value=stored(status_now)):
            UpdateTicketMutation._authorize_update(
                UserWithRights(VIEW, EDIT, RESOLVE, CLOSE), id=TICKET_ID, status=new_status)

    def test_an_edit_may_only_start_work(self):
        self._edit(S.RECEIVED, S.IN_PROGRESS)
        self._edit(S.OPEN, S.IN_PROGRESS)
        self._edit(S.RESOLVED, S.RESOLVED)  # the form sends the unchanged status back

    def test_an_edit_cannot_resolve_close_or_send_back(self):
        for now, new in [(S.IN_PROGRESS, S.RESOLVED), (S.IN_PROGRESS, S.CLOSED), (S.RESOLVED, S.CLOSED),
                         (S.RESOLVED, S.IN_PROGRESS), (S.CLOSED, S.OPEN)]:
            with self.subTest(now=now, new=new), self.assertRaises(ValidationError):
                self._edit(now, new)
