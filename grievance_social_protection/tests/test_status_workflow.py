from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from core.gql.gql_mutations.base_mutation import BaseMutation
from grievance_social_protection import gql_mutations
from grievance_social_protection.gql_mutations import (
    CloseTicketMutation,
    CreateTicketMutation,
    ReopenTicketMutation,
    UpdateTicketMutation,
    _require_status_move,
)
from grievance_social_protection.models import Ticket

S = Ticket.TicketStatus
TICKET_ID = "00000000-0000-0000-0000-000000000000"


class UserWithRights:
    is_authenticated = True

    def __init__(self, *rights):
        self.id = None
        self.username = "tester"
        self.rights = {int(right) for right in rights}

    def has_perms(self, permissions):
        return all(int(permission) in self.rights for permission in permissions)


def stored(status):
    return SimpleNamespace(id=TICKET_ID, attending_staff_id=None, priority="Low", flags=None, status=status)


class StatusMoveTestCase(SimpleTestCase):
    def test_allowed_moves(self):
        for current, new in [
            (S.RECEIVED, S.IN_PROGRESS), (S.OPEN, S.IN_PROGRESS), (S.IN_PROGRESS, S.RESOLVED),
            (S.IN_PROGRESS, S.CLOSED), (S.RESOLVED, S.CLOSED), (S.RESOLVED, S.IN_PROGRESS),
            (S.RECEIVED, S.RECEIVED), (S.CLOSED, None),
        ]:
            with self.subTest(current=current, new=new):
                _require_status_move(stored(current), new)

    def test_refused_moves(self):
        for current, new in [
            (S.RECEIVED, S.CLOSED), (S.RECEIVED, S.RESOLVED), (S.OPEN, S.CLOSED), (S.OPEN, S.RESOLVED),
            (S.CLOSED, S.RECEIVED), (S.CLOSED, S.IN_PROGRESS), (S.RESOLVED, S.RECEIVED),
            (S.IN_PROGRESS, S.RECEIVED),
        ]:
            with self.subTest(current=current, new=new):
                with self.assertRaises(ValidationError):
                    _require_status_move(stored(current), new)

    def test_close_refuses_a_received_grievance(self):
        user = UserWithRights(127000, 127006, 127011)
        info = SimpleNamespace(context=SimpleNamespace(user=user))
        with patch.object(BaseMutation, "mutate_and_get_payload", return_value="closed"):
            for status, closes in [(S.RECEIVED, False), (S.OPEN, False), (S.IN_PROGRESS, True), (S.RESOLVED, True)]:
                with self.subTest(status=status), \
                        patch.object(gql_mutations, "_require_ticket_access", return_value=stored(status)):
                    if closes:
                        self.assertEqual(
                            CloseTicketMutation.mutate_and_get_payload(None, info, id=TICKET_ID, comment="Done"),
                            "closed")
                    else:
                        with self.assertRaises(ValidationError):
                            CloseTicketMutation.mutate_and_get_payload(None, info, id=TICKET_ID, comment="Done")

    def test_reopen_only_a_closed_grievance(self):
        user = UserWithRights(127000, 127009)
        info = SimpleNamespace(context=SimpleNamespace(user=user))
        with patch.object(BaseMutation, "mutate_and_get_payload", return_value="reopened"):
            for status in (S.RECEIVED, S.OPEN, S.IN_PROGRESS, S.RESOLVED, S.CLOSED):
                with self.subTest(status=status), \
                        patch.object(gql_mutations, "_require_ticket_access", return_value=stored(status)):
                    if status == S.CLOSED:
                        self.assertEqual(
                            ReopenTicketMutation.mutate_and_get_payload(None, info, id=TICKET_ID), "reopened")
                    else:
                        with self.assertRaises(ValidationError):
                            ReopenTicketMutation.mutate_and_get_payload(None, info, id=TICKET_ID)

    def test_edit_cannot_reopen_by_status(self):
        user = UserWithRights(127000, 127002, 127006)
        with patch.object(gql_mutations, "_require_ticket_access", return_value=stored(S.CLOSED)):
            with self.assertRaises(ValidationError):
                UpdateTicketMutation._authorize_update(user, id=TICKET_ID, status=S.RECEIVED)

    def test_filing_is_always_received(self):
        sent = {}

        class FakeService:
            def __init__(self, user):
                pass

            def create(self, data):
                sent.update(data)
                return {"success": True, "data": {"id": TICKET_ID}}

        with patch.object(gql_mutations, "TicketService", FakeService):
            CreateTicketMutation._mutate(UserWithRights(127001), client_mutation_id=None, status=S.CLOSED)
        self.assertEqual(sent["status"], S.RECEIVED)
        # a filer without the resolve right may send any status: it is ignored, not refused
        CreateTicketMutation._authorize_create(UserWithRights(127001), status=S.CLOSED)
